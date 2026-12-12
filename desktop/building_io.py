"""Explicit CAD geometry and schedule imports. Imported records remain unapproved."""

from pathlib import Path
import csv, hashlib, io, math, os, re, shutil, tempfile
from domain import (
    ident,
    area,
    perimeter,
    inside,
    simple_polygon,
    parse_number,
    new_cache_dir,
)
from building import SPECS, SYSTEMS, FIELDS, GROUPS, create_element, state, record, evaluate, blank_rate, rate_issues


def convert_dwg(path):
    from ezdxf.addons import odafc
    import ezdxf

    if os.name == "nt" and not odafc.is_installed():
        for base in (os.environ.get("ProgramFiles", ""), os.environ.get("ProgramW6432", "")):
            if not base:
                continue
            matches = sorted(Path(base).glob("ODA/ODAFileConverter*/ODAFileConverter.exe")) + sorted(
                Path(base).glob("ODA/ODA File Converter*/ODAFileConverter.exe")
            )
            if matches:
                ezdxf.options.set("odafc-addon", "win_exec_path", str(matches[-1]))
                break
    if not odafc.is_installed():
        raise ValueError(
            "DWG için bilgisayarınızda ODA File Converter bulunmalı. DXF olarak kaydedip doğrudan yükleyebilirsiniz. Dönüştürücü kurucuya dahil değildir."
        )
    # ODA checks the suffix even when our content detector identifies DWG.
    # Stage a private copy so a renamed file is handled without touching the source.
    if Path(path).suffix.lower() != ".dwg":
        with tempfile.TemporaryDirectory(prefix="metraj-dwg-") as staging:
            staged = Path(staging) / "drawing.dwg"
            shutil.copyfile(path, staged)
            doc = odafc.readfile(str(staged))
    else:
        doc = odafc.readfile(str(path))
    folder = new_cache_dir()
    output = folder / (Path(path).stem + ".dxf")
    try:
        doc.saveas(output)
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    return output


def register_document(project, path, discipline, floor):
    source = Path(path)
    if not source.is_file():
        raise ValueError("Kaynak dosyası bulunamadı.")
    if not source.stat().st_size:
        raise ValueError("Kaynak dosyası boş.")
    if source.stat().st_size > 100 * 1024 * 1024:
        raise ValueError("Tek dosya 100 MB sınırını aşıyor. Katları ayrı yükleyin.")
    content = source.read_bytes()
    digest = hashlib.sha256(content).hexdigest()
    if any(d["hash"] == digest for d in state(project)["documents"]):
        raise ValueError("Bu dosya projeye daha önce eklenmiş. Tekrar metraj oluşturmamak için mevcut kaydı kullanın.")
    folder = new_cache_dir()
    stored = folder / source.name
    stored.write_bytes(content)
    doc = dict(
        id=ident(),
        name=source.name,
        hash=digest,
        stored_path=str(stored),
        discipline=discipline,
        floor=floor,
        status="Yüklendi",
        warnings=[],
        cad=None,
    )
    return doc


def read_cad(path):
    import ezdxf
    from ezdxf import path as dxfpath
    from ezdxf.disassemble import recursive_decompose
    from engine import detect_format
    from cad_reader import unit_factor, entity_hidden, is_xref_insert

    kind = detect_format(path)
    if kind not in ("dxf", "dwg"):
        raise ValueError("Bu dosya CAD çizimi değil. DXF veya DWG seçin.")
    actual = convert_dwg(path) if kind == "dwg" else Path(path)
    drawing = ezdxf.readfile(actual)
    # Same unit table and visibility rules as the plan reader (cad_reader.read),
    # so one drawing yields the same scale and visible content on every screen.
    unit, factor = unit_factor(drawing)
    items = []
    warnings = []
    points = []
    unsupported = 0
    total_points = 0
    hidden = 0
    for e in drawing.modelspace().query("INSERT"):
        if is_xref_insert(drawing, e):
            warnings.append("Harici referans (XREF) içerikleri alınmadı: " + e.dxf.name)
            continue
        if entity_hidden(drawing, e):
            hidden += 1
            continue
        attrs = {x.dxf.tag.upper(): x.dxf.text for x in e.attribs}
        insert = e.ocs().to_wcs(e.dxf.insert)  # rotated/extruded inserts: OCS → WCS
        point = [insert.x, -insert.y]
        if any(not math.isfinite(v) or abs(v) > 1e12 for v in point + [insert.z]):
            raise ValueError("CAD dosyasında geçersiz koordinat var.")
        items.append(
            dict(
                handle=e.dxf.handle,
                layer=e.dxf.layer,
                mode="count",
                count=1.0,
                points=[point],
                points3d=[point + [insert.z]],
                attrs=attrs,
                block=e.dxf.name,
            )
        )
    for index, e in enumerate(recursive_decompose(drawing.modelspace())):
        if index > 50000:
            raise ValueError("CAD dosyası çok büyük; katı ayrı kaydedin.")
        if e.dxftype() not in ("INSERT",) and entity_hidden(drawing, e):
            hidden += 1
            continue
        if e.dxftype() not in ("LINE", "LWPOLYLINE", "POLYLINE", "ARC", "CIRCLE", "ELLIPSE", "SPLINE"):
            if e.dxftype() not in ("TEXT", "MTEXT", "ATTRIB", "ATTDEF", "DIMENSION", "POINT", "LEADER"):
                unsupported += 1
            continue
        try:
            p = dxfpath.make_path(e)
            coords = []
            for v in p.flattening(0.001 / factor if factor else 0.1, segments=16):
                if len(coords) >= 20000 or total_points >= 200000:
                    raise OverflowError(
                        "CAD çizgilerinin ayrıntısı sınırı aşıyor. İlgili katı sadeleştirip tekrar yükleyin."
                    )
                if any(not math.isfinite(n) or abs(n) > 1e12 for n in (v.x, v.y, v.z)):
                    raise OverflowError("CAD dosyasında geçersiz koordinat var.")
                coords.append((v.x, -v.y, v.z))
                total_points += 1
            if len(coords) < 2:
                continue
            xy = [[v[0], v[1]] for v in coords]
            closed = math.dist(coords[0], coords[-1]) < 1e-8
            mode = "area" if closed and len(coords) > 3 else "length"
            if closed:
                xy = xy[:-1]
            if mode == "area" and max(c[2] for c in coords) - min(c[2] for c in coords) > 1e-7:
                unsupported += 1
                continue
            if mode == "area" and not simple_polygon(xy):
                unsupported += 1
                continue
            item = dict(
                handle=e.dxf.get("handle") or "virtual-" + str(index),
                layer=e.dxf.layer,
                mode=mode,
                points=xy,
                points3d=[list(v) for v in (coords[:-1] if closed else coords)],
                raw_length=sum(math.dist(a, b) for a, b in zip(coords, coords[1:])),
                attrs={},
            )
            if mode == "area":
                item["raw_area"] = area(xy)
                item["raw_perimeter"] = perimeter(xy)
            items.append(item)
            points.extend(xy)
        except OverflowError as error:
            raise ValueError(str(error)) from error
        except (ValueError, TypeError, AttributeError):
            unsupported += 1
    if unsupported:
        warnings.append(f"{unsupported} geometri okunamadı; kaynak çizimi kontrol edin.")
    if hidden:
        warnings.append(f"{hidden} öğe kapalı/donmuş katmanda veya gizli olduğu için alınmadı.")
    if not factor:
        warnings.append("Çizim birimi bilinmiyor; birimi veya tek referans ölçüyü belirleyin.")
    layers = {}
    for item in items:
        layers[item["layer"]] = layers.get(item["layer"], 0) + 1
    return dict(items=items, layers=layers, unit=unit, factor=factor, warnings=warnings)


def suggested_kind(layer):
    normalized = (
        layer.casefold()
        .replace("ı", "i")
        .replace("ş", "s")
        .replace("ö", "o")
        .replace("ü", "u")
        .replace("ç", "c")
        .replace("ğ", "g")
    )
    if normalized.startswith("qto_") and normalized[4:] in SPECS:
        return normalized[4:]
    words = {
        "kolon": "column",
        "column": "column",
        "kiris": "beam",
        "beam": "beam",
        "doseme": "slab",
        "slab": "slab",
        "radye": "foundation",
        "temel": "foundation",
        "grobeton": "lean",
        "hafriyat": "excavation",
        "kablo": "cable",
        "oluk": "gutter",
    }
    tokens = set(re.split(r"[^a-z]+", normalized))
    found = {kind for word, kind in words.items() if word in tokens}
    return next(iter(found)) if len(found) == 1 else ""


def canonical_geometry(points, closed):
    values = [tuple(round(v, 7) for v in p) for p in points]
    if not values:
        return ()
    if not closed:
        return min(tuple(values), tuple(reversed(values)))
    start = min(range(len(values)), key=lambda i: values[i])
    forward = values[start:] + values[:start]
    reverse = [forward[0]] + list(reversed(forward[1:]))
    return min(tuple(forward), tuple(reverse))


def cad_elements(document, mappings, system, factor=None):
    cad = document["cad"]
    f = factor if factor is not None else cad["factor"]
    if f is None or not math.isfinite(f) or f <= 0:
        raise ValueError("Çizim birimini / referans ölçüyü doğrulayın.")
    elements = []
    skipped = 0
    seen = set()
    items = []
    unique = set()
    for item in cad["items"]:
        identity = (
            item["layer"],
            item["mode"],
            canonical_geometry(item.get("points3d", item["points"]), item["mode"] == "area"),
            item.get("block", ""),
            json_token(item.get("attrs", {})),
        )
        if identity in unique:
            skipped += 1
            continue
        unique.add(identity)
        items.append(item)
    parents = {}
    holes = {}
    layers = {item["layer"] for item in items if item["mode"] == "area" and mappings.get(item["layer"])}
    for layer in layers:
        shapes = [item for item in items if item["layer"] == layer and item["mode"] == "area"]
        if len(shapes) > 1000:
            raise ValueError("Bir katmanda 1000 üzeri alan var. İlgili katı / alanları ayrı DXF olarak yükleyin.")
        for item in shapes:

            def elevation(shape):
                return shape.get("points3d", [[0, 0, 0]])[0][2]

            containing = [
                j
                for j in shapes
                if j is not item
                and abs(elevation(j) - elevation(item)) < 1e-7
                and j["raw_area"] > item["raw_area"]
                and all(inside(pt, j["points"]) for pt in item["points"])
            ]
            parents[id(item)] = containing
            if containing:
                immediate = min(containing, key=lambda j: j["raw_area"])
                holes.setdefault(id(immediate), []).append(item)

    for item in items:
        kind = mappings.get(item["layer"])
        if not kind:
            continue
        attrs = item.get("attrs", {})
        explicit = attrs.get("MTJ_KIND", "").strip()
        if explicit in SPECS:
            kind = explicit
        spec = SPECS[kind]
        mode = item["mode"]
        if kind == "rebar" and mode == "count":
            params = {
                key: parse_number(attrs[tag])
                for key, tag in [("diameter", "DIAM_MM"), ("length", "CUT_LENGTH_M"), ("count", "COUNT")]
                if attrs.get(tag)
            }
        elif mode != spec.geometry:
            skipped += 1
            continue
        elif mode == "area":
            # Contained closed loops in the SAME layer represent void candidates.
            if len(parents.get(id(item), [])) % 2:
                continue
            inner = holes.get(id(item), [])
            params = {"area": (item["raw_area"] - sum(j["raw_area"] for j in inner)) * f * f}
            if "perimeter" in spec.fields:
                params["perimeter"] = (item["raw_perimeter"] + sum(j["raw_perimeter"] for j in inner)) * f
        elif mode == "length":
            params = {"length": item["raw_length"] * f}
        else:
            params = {"count": item["count"]}
        for key in spec.fields:
            tag = key.upper() + "_SI"
            if attrs.get(tag):
                params[key] = parse_number(attrs[tag])
        geometry = [[round(x * f, 7), round(y * f, 7)] for x, y in item["points"]]
        geometry3d = [[round(v * f, 7) for v in pt] for pt in item.get("points3d", item["points"])]
        token = (kind, canonical_geometry(geometry3d, mode == "area"), json_token(params), item.get("block", ""))
        if token in seen:
            skipped += 1
            continue
        seen.add(token)
        source = dict(
            document_id=document["id"],
            hash=document["hash"],
            handle=item["handle"],
            layer=item["layer"],
            description=document["name"] + " / " + item["layer"] + " / " + item["handle"],
            geometry=geometry,
            geometry3d=geometry3d,
            method="CAD vektör / açık katman eşlemesi",
            factor=f,
        )
        e = create_element(
            kind,
            name=spec.name + " " + item["handle"],
            floor=document["floor"],
            system=system,
            params=params,
            source=source,
        )
        if attrs.get("RATE_CODE") and len(spec.outputs) == 1:
            e["rate_codes"][spec.outputs[0][0]] = attrs["RATE_CODE"].strip()
        elements.append(e)
    return elements, skipped


def json_token(value):
    import json

    return json.dumps(value, sort_keys=True)


def append_elements(project, elements):
    existing = {
        (e.get("source", {}).get("document_id"), e.get("source", {}).get("handle"), e["kind"])
        for e in state(project)["elements"]
    }
    for e in elements:
        token = (e.get("source", {}).get("document_id"), e.get("source", {}).get("handle"), e["kind"])
        if token[0] and token[1] and token in existing:
            raise ValueError("Bu kaynak eleman daha önce metraja alınmış: " + e["name"])
        existing.add(token)
        evaluate(project, e)
    state(project)["elements"].extend(elements)
    record(project, "Metraj aktarımı", str(len(elements)) + " kalem")


def csv_records(path):
    path = Path(path)
    if path.stat().st_size > 16 * 1024 * 1024:
        raise ValueError("CSV cetveli 16 MB sınırını aşıyor.")
    try:
        text = path.read_text("utf-8-sig")
    except UnicodeDecodeError:
        try:
            text = path.read_text("cp1254")
        except UnicodeDecodeError as error:
            raise ValueError("Cetvel metin kodlaması okunamadı. UTF-8 CSV olarak kaydedin.") from error
    if "\x00" in text:
        raise ValueError("Cetvel UTF-8 veya Windows Türkçe kodlamasında bir metin dosyası olmalı.")
    try:
        dialect = csv.Sniffer().sniff(text[:8192], delimiters=";,\t")
    except csv.Error:
        dialect = None
    reader = csv.DictReader(io.StringIO(text), dialect=dialect or csv.excel, **({} if dialect else {"delimiter": ";"}))
    headers = reader.fieldnames
    if not headers or any(not h.strip() for h in headers) or len(set(h.strip() for h in headers)) != len(headers):
        raise ValueError("Cetvel başlıkları boş veya tekrarlanmış.")
    reader.fieldnames = [h.strip() for h in headers]
    rows = []
    for index, row in enumerate(reader, 2):
        if None in row:
            raise ValueError(f"Satır {index}: sütun sayısı başlıkla uyuşmuyor.")
        if index > 50001:
            raise ValueError("Cetvel 50.000 satır sınırını aşıyor.")
        rows.append({key: value if value is not None else "" for key, value in row.items()})
    return rows


def import_schedule(path, project, document):
    elements = []
    for index, row in enumerate(csv_records(path), 2):
        if not any(str(x or "").strip() for x in row.values()):
            continue
        if None in row:
            raise ValueError(f"Satır {index}: sütun sayısı başlıkla uyuşmuyor.")
        try:
            kind = row.get("kind", "").strip()
            params = {
                k: parse_number(row[k]) for k in list(FIELDS) + ["repeat", "form_deduction"] if row.get(k, "").strip()
            }
            e = create_element(
                kind,
                name=row.get("name", ""),
                floor=row.get("floor", "") or document["floor"],
                system=row.get("system", "") or state(project)["systems"][0],
                params=params,
                source={
                    "document_id": document["id"],
                    "hash": document["hash"],
                    "handle": "row-" + str(index),
                    "description": document["name"]
                    + " / satır "
                    + str(index)
                    + ((" / " + row["source"]) if row.get("source") else ""),
                    "method": "Cetvel",
                },
            )
            if kind == "quantity":
                e["unit"] = row.get("unit", "m²")
                e["group"] = row.get("group") or GROUPS[2]
            if row.get("rate_code"):
                if len(SPECS[kind].outputs) != 1:
                    raise ValueError("Birden fazla çıktı için ayrı fiyat eşlemesi gerekir.")
                e["rate_codes"][SPECS[kind].outputs[0][0]] = row["rate_code"]
            evaluate(project, e)
            elements.append(e)
        except (ValueError, KeyError) as error:
            raise ValueError(f"Satır {index}: {error}") from None
    return elements


def import_rates(path, currency):
    rates = {}
    for index, row in enumerate(csv_records(path), 2):
        try:
            code = row["code"].strip()
            if not code or code in rates:
                raise ValueError("Boş veya tekrarlanan fiyat kodu.")
            r = blank_rate(code, row.get("name", code), row["unit"], row.get("currency") or currency)
            for key in ("price", "labor", "equipment", "waste"):
                if row.get(key, "").strip():
                    r[key] = parse_number(row[key])
            r["source"] = row.get("source", "")
            r["date"] = row.get("date", "")
            r["confirmed"] = False
            rate_issues(r, r["unit"], currency)
            rates[code] = r
        except (ValueError, KeyError) as error:
            raise ValueError(f"Fiyat cetveli satır {index}: {error}") from None
    return rates


def pdf_rebar_schedule(path, project, document):
    """Read explicitly headed vector-PDF BBS tables; never infer units from values."""
    import pdfplumber, unicodedata

    def clean(text):
        text = (text or "").lower().replace("ı", "i").replace("ø", "cap").replace("φ", "cap")
        return re.sub("[^a-z0-9]", "", unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode())

    aliases = {
        "diameter": {"capmm", "donaticapimm", "diametermm", "cap"},
        "count": {"adet", "sayi", "count", "quantity"},
        "length": {"boym", "kesimboyum", "lengthm", "boycm", "kesimboyucm", "lengthcm"},
        "position": {"poz", "pozno", "barno", "position"},
    }
    elements = []
    warnings = []
    with pdfplumber.open(path) as pdf:
        if len(pdf.pages) > 80:
            raise ValueError("Tek aktarımda 80 PDF sayfası desteklenir.")
        for page_no, page in enumerate(pdf.pages, 1):
            for table_no, table in enumerate(page.extract_tables(), 1):
                if not table:
                    continue
                header = [clean(c) for c in table[0]]
                columns = {
                    key: next((i for i, v in enumerate(header) if v in names), None) for key, names in aliases.items()
                }
                if any(columns[key] is None for key in ("diameter", "count", "length")):
                    continue
                # Bare 'cap' is ambiguous: require its explicit mm unit.
                if header[columns["diameter"]] == "cap":
                    warnings.append(f"Sayfa {page_no}: çap birimi yazmayan cetvel otomatik alınmadı.")
                    continue
                length_factor = 0.01 if header[columns["length"]].endswith("cm") else 1.0
                for row_no, row in enumerate(table[1:], 2):
                    if not any(row) or any("toplam" in clean(x) or clean(x) == "total" for x in row):
                        continue
                    params = {}
                    failed = False
                    for key in ("diameter", "count", "length"):
                        raw = row[columns[key]] if columns[key] < len(row) else None
                        if raw is None or not str(raw).strip():
                            continue
                        try:
                            params[key] = parse_number(raw) * (length_factor if key == "length" else 1)
                        except ValueError:
                            failed = True
                            break
                    if failed:
                        warnings.append(f"Sayfa {page_no}, cetvel {table_no}, satır {row_no}: sayı okunamadı.")
                        continue
                    position = (
                        row[columns["position"]]
                        if columns["position"] is not None and columns["position"] < len(row)
                        else str(row_no)
                    )
                    source = {
                        "document_id": document["id"],
                        "hash": document["hash"],
                        "handle": f"pdf-{page_no}-{table_no}-{row_no}",
                        "description": document["name"] + f" / sayfa {page_no} / cetvel {table_no} / poz {position}",
                        "method": "Açık başlıklı vektör PDF donatı cetveli",
                    }
                    e = create_element(
                        "rebar",
                        name="Donatı " + str(position),
                        floor=document["floor"],
                        system=SYSTEMS[0],
                        params=params,
                        source=source,
                    )
                    try:
                        evaluate(project, e)
                    except ValueError as error:
                        warnings.append(source["description"] + ": " + str(error))
                        continue
                    elements.append(e)
    return elements, warnings
