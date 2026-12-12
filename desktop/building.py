"""Building-wide quantity takeoff. No structural sizing or guessed reinforcement.

Every amount has a formula, source, unit and content-based approval. Blank input
is unknown, never zero. A price change never changes an approved quantity.
"""

from __future__ import annotations
from dataclasses import dataclass, asdict
from datetime import date, datetime, timezone
import copy, hashlib, json, math
from domain import ident, money, parse_number, cost_rows, measure

SYSTEMS = ("Betonarme", "Çelik konstrüksiyon", "Hafif çelik")
OTHER_GROUP = "Diğer giderler"
GROUPS = ("Hafriyat ve temel", "Taşıyıcı sistem", "Duvar ve ince işler", "Çatı ve cephe", "Elektrik ve mekanik")
# key: user label, unit. All geometry is normalized to SI before calculation.
FIELDS = {
    "area": ("Net plan / kesit alanı", "m²"),
    "perimeter": ("Kalıplanan çevre", "m"),
    "depth": ("Kazı derinliği", "m"),
    "thickness": ("Kalınlık", "m"),
    "height": ("Net yükseklik", "m"),
    "length": ("Net / kesim uzunluğu", "m"),
    "width": ("Genişlik", "m"),
    "beam_depth": ("Toplam kiriş yüksekliği", "m"),
    "slab_thickness": ("Döşeme kalınlığı", "m"),
    "openings": ("Boşluk alanı", "m²"),
    "diameter": ("Donatı çapı", "mm"),
    "count": ("Adet / tekrar", "adet"),
    "mass_per_m": ("Cetveldeki birim ağırlık", "kg/m"),
    "density": ("Yoğunluk", "kg/m³"),
    "slope": ("Çatı eğimi", "derece"),
    "faces": ("Kaplanan yüz sayısı", "adet"),
    "rise": ("Rıht yüksekliği", "m"),
    "tread": ("Basamak genişliği", "m"),
    "steps": ("Basamak sayısı", "adet"),
    "landing_volume": ("Sahanlık beton hacmi", "m³"),
    "deduction": ("Hacim düşümü", "m³"),
    "vertical": ("Düşey / ilave güzergâh", "m"),
    "form_deduction": ("Kalıptan kiriş / ilave alan düşümü", "m²"),
    "runs": ("Paralel hat / kablo adedi", "adet"),
    "quantity": ("Net miktar", ""),
}


@dataclass(frozen=True)
class Spec:
    name: str
    group: str
    fields: tuple
    outputs: tuple
    note: str
    geometry: str = ""


# outputs are code, label, unit. Prices are intentionally NOT bundled.
SPECS = {
    "excavation": Spec(
        "Hafriyat (düşey cidarlı)",
        GROUPS[0],
        ("area", "depth"),
        (("excavation", "Hafriyat", "m³"),),
        "Net yatay alan × derinlik. Şevli/kademeli kazıda hacim cetveli kullanın.",
        "area",
    ),
    "fill": Spec(
        "Dolgu ve sıkıştırma",
        GROUPS[0],
        ("area", "thickness"),
        (("fill", "Yerinde sıkışmış dolgu", "m³"),),
        "Yerinde sıkışmış hacimdir. Kamyon/gevşek hacim değildir.",
        "area",
    ),
    "lean": Spec(
        "Temel altı grobeton",
        GROUPS[0],
        ("area", "thickness"),
        (("lean", "Grobeton", "m³"),),
        "Net taban alanı × kalınlık.",
        "area",
    ),
    "foundation": Spec(
        "Radye / mütemadi temel",
        GROUPS[0],
        ("area", "thickness", "perimeter"),
        (("foundation", "Temel betonu", "m³"), ("foundation_form", "Temel yan kalıbı", "m²")),
        "Net temel alanı × kalınlık; yalnız kalıplanan dış çevre × kalınlık. Donatı ayrı pozlarla hesaplanır.",
        "area",
    ),
    "waterproof": Spec(
        "Temel su yalıtımı",
        GROUPS[0],
        ("area",),
        (("waterproof", "Temel su yalıtımı", "m²"),),
        "Uygulanan gerçek yüzey alanı; düşey dönüşleri ayrı yüzey olarak ekleyin.",
        "area",
    ),
    "column": Spec(
        "Betonarme kolon",
        GROUPS[1],
        ("area", "perimeter", "height"),
        (("column", "Kolon betonu", "m³"), ("column_form", "Kolon yan kalıbı", "m²")),
        "Kesit alanı × net yükseklik; kalıplanan kesit çevresi × net yükseklik. Döşeme ile çakışmayı net yükseklikte dışlayın.",
        "area",
    ),
    "beam": Spec(
        "Betonarme kiriş",
        GROUPS[1],
        ("length", "width", "beam_depth", "slab_thickness"),
        (("beam", "Kiriş betonu (döşeme altı)", "m³"), ("beam_form", "Kiriş alt ve yan kalıbı", "m²")),
        "Kolon yüzleri arası net uzunluk kullanılır. Döşemeye giren kısım tekrar beton sayılmaz. Kalıp: alt + iki yan.",
        "length",
    ),
    "slab": Spec(
        "Betonarme döşeme",
        GROUPS[1],
        ("area", "thickness", "form_deduction"),
        (("slab", "Döşeme betonu", "m³"), ("slab_form", "Döşeme alt kalıbı", "m²")),
        "Alan: boşluklar çıkarılmış döşeme. Alt kalıptan kiriş taban izdüşümleri ayrıca düşülmelidir.",
        "area",
    ),
    "shear": Spec(
        "Betonarme perde",
        GROUPS[1],
        ("length", "height", "thickness", "openings"),
        (("shear", "Perde betonu", "m³"), ("shear_form", "Perde iki yüz kalıbı", "m²")),
        "İki ana yüz hesaplanır; uç/boşluk sövesi kalıbı ayrıca eklenir.",
        "length",
    ),
    "stairs": Spec(
        "Betonarme merdiven",
        GROUPS[1],
        ("width", "thickness", "rise", "tread", "steps", "landing_volume"),
        (("stairs", "Merdiven betonu", "m³"),),
        "Düz kollu merdiven: eğik plak + üçgen basamaklar + sahanlık. Döner merdiven hacim cetveliyle girilir.",
    ),
    "rebar": Spec(
        "Donatı poz cetveli",
        GROUPS[1],
        ("diameter", "length", "count"),
        (("rebar", "Donatı çeliği", "kg"),),
        "Kesim boyu kanca, büküm ve bindirmeleri içermelidir. Çap/adet/boy olmadan kg/m³ katsayısıyla kesin miktar üretilmez.",
    ),
    "steel": Spec(
        "Çelik profil",
        GROUPS[1],
        ("length", "mass_per_m"),
        (("steel", "Çelik profil", "kg"),),
        "Net/kesim boyu × üretici veya proje cetvelindeki kg/m. Birleşim levhası ve bulonlar ayrı kalemdir.",
        "length",
    ),
    "light_steel": Spec(
        "Hafif çelik profil",
        GROUPS[1],
        ("length", "mass_per_m"),
        (("light_steel", "Hafif çelik profil", "kg"),),
        "Gerçek açınımı dikkate alan üretici kg/m değeri kullanılır. Taşıyıcı profil aralığı tasarlanmaz.",
        "length",
    ),
    "plate": Spec(
        "Çelik bağlantı levhası",
        GROUPS[1],
        ("area", "thickness", "density"),
        (("plate", "Çelik levha", "kg"),),
        "Net levha alanı × kalınlık × proje/malzeme yoğunluğu.",
        "area",
    ),
    "bolts": Spec(
        "Bulon / bağlantı elemanı",
        GROUPS[1],
        ("count",),
        (("bolts", "Bulon takımı", "adet"),),
        "Her farklı çap/sınıfı farklı malzeme kodu ile tutun.",
        "count",
    ),
    "masonry": Spec(
        "Tuğla / gazbeton duvar",
        GROUPS[2],
        ("length", "height", "thickness", "openings"),
        (("masonry", "Duvar örümü", "m³"),),
        "(Uzunluk × yükseklik − boşluklar) × kalınlık. İki komşu mahalden aynı duvarı tekrar saymayın.",
        "length",
    ),
    "plaster": Spec(
        "İç / dış sıva",
        GROUPS[2],
        ("area", "faces"),
        (("plaster", "Sıva", "m²"),),
        "Boşluklar düşülmüş net yüz alanı × uygulanan yüz sayısı.",
        "area",
    ),
    "screed": Spec(
        "Şap", GROUPS[2], ("area", "thickness"), (("screed", "Şap", "m³"),), "Net zemin alanı × şap kalınlığı.", "area"
    ),
    "insulation": Spec(
        "Isı / ses yalıtımı",
        GROUPS[2],
        ("area",),
        (("insulation", "Isı / ses yalıtımı", "m²"),),
        "Kalınlık ve ürün malzeme tanımında belirtilir.",
        "area",
    ),
    "drywall": Spec(
        "Alçıpan / panel duvar",
        GROUPS[2],
        ("area", "faces"),
        (("drywall", "Levha kaplama", "m²"), ("panel_insulation", "Panel içi yalıtım", "m²")),
        "Net panel alanı × levha yüz/kat sayısı; yalıtım bir net alan. Profiller ayrı cetvelden alınır.",
        "area",
    ),
    "joinery": Spec(
        "Kapı / pencere doğrama",
        GROUPS[2],
        ("area",),
        (("joinery", "Doğrama", "m²"),),
        "Net doğrama ölçüsü; duvar boşluğu alanından ayrı maliyet kalemidir.",
        "area",
    ),
    "roof": Spec(
        "Eğimli çatı kaplaması",
        GROUPS[3],
        ("area", "slope"),
        (("roof", "Çatı kaplaması", "m²"), ("roof_insulation", "Çatı yalıtımı", "m²")),
        "Net yatay izdüşüm / cos(eğim). Farklı eğimler ayrı yüzeylerdir. Saçaklar izdüşüme dahil olmalı.",
        "area",
    ),
    "gutter": Spec(
        "Dere / oluk / iniş",
        GROUPS[3],
        ("length",),
        (("gutter", "Dere / oluk / iniş", "m"),),
        "Çizimdeki gerçek hat uzunluğu; farklı ürünler ayrı kalemlerdir.",
        "length",
    ),
    "facade": Spec(
        "Cephe mantolama / kaplama",
        GROUPS[3],
        ("area",),
        (("facade_insulation", "Cephe mantolama", "m²"), ("facade_cover", "Cephe kaplama", "m²")),
        "Boşluklar çıkarılmış gerçek cephe alanı. Üst üste gelen farklı katmanlar ayrı ürünlerdir.",
        "area",
    ),
    "cable": Spec(
        "Elektrik kablo / boru güzergâhı",
        GROUPS[4],
        ("length", "vertical", "runs"),
        (("cable", "Kablo / elektrik borusu", "m"),),
        "(Plan uzunluğu + düşey/ilave uzunluk) × paralel hat adedi. Kesit ve tip malzeme adında tutulur.",
        "length",
    ),
    "pipe": Spec(
        "Mekanik boru / kanal hattı",
        GROUPS[4],
        ("length", "vertical"),
        (("pipe", "Mekanik hat", "m"),),
        "Plan + düşey/ilave hat uzunluğu. Dirsek, fittings ve ekipmanlar ayrı kalemdir.",
        "length",
    ),
    "fixture": Spec(
        "Priz / armatür / vitrifiye / cihaz",
        GROUPS[4],
        ("count",),
        (("fixture", "Tesisat cihazı / elemanı", "adet"),),
        "Aynı ürün tipi sayılır; farklı ürünlere ayrı fiyat kodu atayın.",
        "count",
    ),
    "quantity": Spec(
        "Doğrulanmış metraj cetveli",
        GROUPS[2],
        ("quantity",),
        (("custom", "Cetvel kalemi", "m²"),),
        "Kaynağı ve birimi belirtilmiş net miktar. Otomatik geometrik algılama değildir.",
    ),
}
OPTIONAL = {"deduction": 0.0, "form_deduction": 0.0, "repeat": 1}
UNITS = ("m", "m²", "m³", "kg", "ton", "adet", "iş", "gün", "ay")


def state(project):
    data = project.construction
    data.setdefault("systems", [SYSTEMS[0]])
    for key in ("elements", "documents", "history"):
        data.setdefault(key, [])
    for key in ("defaults", "rates", "scope"):
        data.setdefault(key, {})
    data.setdefault(
        "cost",
        {
            "general_percent": project.contingency,
            "site_fixed": 0.0,
            "profit_percent": 0.0,
            "vat_percent": project.vat,
            "confirmed": False,
        },
    )
    if project.extras:
        # Migrate, never discard or count both the old and new representation.
        for item in project.extras:
            element = create_element(
                "quantity",
                name=item["name"],
                floor="Proje geneli",
                system=data["systems"][0],
                params={"quantity": item["net"]},
                source={"description": "Önceki sürüm ek gider kaydı: " + item["name"], "method": "V1 aktarımı"},
            )
            element["unit"] = item["unit"]
            element["group"] = OTHER_GROUP
            code = "extra:" + element["id"]
            element["rate_codes"] = {"custom": code}
            rate = blank_rate(code, item["name"], item["unit"], project.currency)
            rate.update(
                price=item["price"],
                labor=item.get("labor_price", 0),
                equipment=0.0,
                waste=item.get("waste", 0),
                source="Önceki proje fiyat kaydı",
            )
            data["elements"].append(element)
            data["rates"][code] = rate
        project.extras = []
    return data


def finite(value, label, minimum=0):
    if isinstance(value, bool):
        raise ValueError(label + ": geçerli sayı gerekli.")
    number = parse_number(value)
    if number < minimum:
        raise ValueError(label + ": negatif değer kullanılamaz.")
    return number


def create_element(kind, *, name="", floor="", system=SYSTEMS[0], params=None, source=None):
    if kind not in SPECS:
        raise ValueError("Desteklenmeyen imalat türü.")
    if system not in SYSTEMS:
        raise ValueError("Yapı sistemi seçin.")
    return dict(
        id=ident(),
        kind=kind,
        name=name or SPECS[kind].name,
        floor=floor,
        system=system,
        params=dict(params or {}),
        source=dict(source or {}),
        rate_codes={},
        unit="m²",
        group=SPECS[kind].group,
        approved_hash="",
        excluded=False,
        exclusion_reason="",
    )


def parameters(project, element):
    s = state(project)
    kind = element["kind"]
    values = copy.deepcopy(s["defaults"].get("*|" + kind, {}))
    values.update(s["defaults"].get(element["floor"] + "|" + kind, {}))
    values.update({k: v for k, v in element["params"].items() if v is not None})
    return values


def signature(project, element):
    keys = {
        k: element.get(k)
        for k in ("id", "kind", "name", "floor", "system", "source", "group", "unit", "excluded", "exclusion_reason")
    }
    keys["parameters"] = parameters(project, element)
    if element.get("source", {}).get("linked_rooms"):
        from wall_network import room_source_state

        keys["linked_rooms"] = room_source_state(project, element["source"]["linked_rooms"])
    return hashlib.sha256(json.dumps(keys, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def record(project, action, subject):
    state(project)["history"].append(
        {"time": datetime.now(timezone.utc).isoformat(), "action": action, "subject": subject}
    )


def evaluate(project, element):
    if element.get("group") not in GROUPS + (OTHER_GROUP,) or element.get("system") not in SYSTEMS:
        raise ValueError("Geçersiz iş grubu veya yapı sistemi.")
    spec = SPECS[element["kind"]]
    params = parameters(project, element)
    missing = []
    if element.get("source", {}).get("linked_rooms"):
        from wall_network import room_source_state

        previous = element["source"]["linked_rooms"]
        if room_source_state(project, previous) != previous:
            return {
                "rows": [],
                "issues": ["Bağlı mahal / ölçek değişti. Ortak duvarı kaldırıp güncel sınırdan yeniden eşleyin."],
                "formula": spec.note,
                "params": params,
            }
    for key in spec.fields:
        if params.get(key) is None:
            missing.append(FIELDS[key][0])
    if missing:
        return {"rows": [], "issues": ["Eksik: " + ", ".join(missing)], "formula": spec.note, "params": params}
    v = {key: finite(val, FIELDS.get(key, (key, ""))[0]) for key, val in params.items() if val is not None}
    for key in spec.fields:
        if (
            key
            not in (
                "openings",
                "slab_thickness",
                "slope",
                "landing_volume",
                "vertical",
                "quantity",
                "perimeter",
                "form_deduction",
            )
            and v[key] <= 0
        ):
            raise ValueError(FIELDS[key][0] + ": sıfırdan büyük olmalı.")
    for key in ("count", "steps", "faces", "runs", "repeat"):
        if key in v and (v[key] < 1 or not v[key].is_integer()):
            raise ValueError(FIELDS.get(key, (key, ""))[0] + ": pozitif tam sayı gerekli.")
    k = element["kind"]
    values = []
    trace = []

    def add(code, q, formula):
        if not math.isfinite(q) or q < -1e-9:
            raise ValueError("Düşüm, hesaplanan miktarı aşıyor: " + code)
        label, unit = next((label, unit) for c, label, unit in spec.outputs if c == code)
        if k == "quantity":
            label = element["name"]
            unit = element.get("unit", "m²")
        if unit not in UNITS:
            raise ValueError("Metraj birimi geçersiz.")
        repeat = v.get("repeat", 1)
        q = max(0.0, q) * repeat
        trace.append(formula + f"; tekrar={repeat:g}")
        values.append(
            {
                "code": element.get("rate_codes", {}).get(code, code),
                "base_code": code,
                "kind": label,
                "net": q,
                "unit": unit,
                "formula": trace[-1],
            }
        )

    a = v.get("area", 0)
    l = v.get("length", 0)
    h = v.get("height", 0)
    t = v.get("thickness", 0)
    ded = v.get("deduction", 0)
    if k == "excavation":
        add(k, a * v["depth"] - ded, f"{a:g} × {v['depth']:g} − {ded:g}")
    elif k in ("lean", "fill", "screed"):
        add(k, a * t - ded, f"{a:g} × {t:g} − {ded:g}")
    elif k == "foundation":
        add(k, a * t - ded, f"{a:g} × {t:g} − {ded:g}")
        add("foundation_form", v["perimeter"] * t, f"{v['perimeter']:g} × {t:g}")
    elif k == "column":
        add(k, a * h - ded, f"{a:g} × {h:g} − {ded:g}")
        add(
            "column_form",
            v["perimeter"] * h - v.get("form_deduction", 0),
            f"{v['perimeter']:g} × {h:g} − {v.get('form_deduction',0):g}",
        )
    elif k == "beam":
        d = v["beam_depth"] - v["slab_thickness"]
        if d < 0:
            raise ValueError("Kiriş yüksekliği döşeme kalınlığından küçük olamaz.")
        add(
            k,
            l * v["width"] * d - ded,
            f"{l:g} × {v['width']:g} × ({v['beam_depth']:g} − {v['slab_thickness']:g}) − {ded:g}",
        )
        add(
            "beam_form",
            l * (v["width"] + 2 * d) - v.get("form_deduction", 0),
            f"{l:g} × ({v['width']:g} + 2 × {d:g}) − {v.get('form_deduction',0):g}",
        )
    elif k == "slab":
        add(k, a * t - ded, f"{a:g} × {t:g} − {ded:g}")
        add("slab_form", a - v.get("form_deduction", 0), f"{a:g} − kiriş/düşüm {v.get('form_deduction',0):g}")
    elif k in ("shear", "masonry"):
        net = l * h - v["openings"]
        if net < 0:
            raise ValueError("Boşluklar duvar alanını aşıyor.")
        add(k, net * t - ded, f"({l:g} × {h:g} − {v['openings']:g}) × {t:g} − {ded:g}")
        if k == "shear":
            add("shear_form", net * 2 - v.get("form_deduction", 0), f"2 × {net:g} − {v.get('form_deduction',0):g}")
    elif k == "stairs":
        n = v["steps"]
        rise = v["rise"]
        tread = v["tread"]
        w = v["width"]
        add(
            k,
            w * t * n * math.hypot(rise, tread) + n * rise * tread * w / 2 + v["landing_volume"] - ded,
            f"{w:g} × {t:g} × {n:g} × √({rise:g}²+{tread:g}²) + {n:g} × {rise:g} × {tread:g} × {w:g}/2 + {v['landing_volume']:g} − {ded:g}",
        )
    elif k == "rebar":
        density = v.get("density", 7850.0)
        add(
            k,
            math.pi * (v["diameter"] / 1000) ** 2 / 4 * density * l * v["count"],
            f"π/4 × ({v['diameter']:g}/1000)² × {density:g} × {l:g} × {v['count']:g}",
        )
    elif k in ("steel", "light_steel"):
        add(k, l * v["mass_per_m"], f"{l:g} × {v['mass_per_m']:g}")
    elif k == "plate":
        add(k, a * t * v["density"], f"{a:g} × {t:g} × {v['density']:g}")
    elif k in ("bolts", "fixture"):
        add(k, v["count"], f"{v['count']:g} adet")
    elif k in ("waterproof", "insulation", "joinery"):
        add(k, a, f"{a:g} m²")
    elif k == "plaster":
        add(k, a * v["faces"], f"{a:g} × {v['faces']:g}")
    elif k == "drywall":
        add(k, a * v["faces"], f"{a:g} × {v['faces']:g}")
        add("panel_insulation", a, f"{a:g} m²")
    elif k == "roof":
        if not 0 <= v["slope"] < 80:
            raise ValueError("Çatı eğimi 0 ile 80 derece arasında olmalı.")
        q = a / math.cos(math.radians(v["slope"]))
        for code in ("roof", "roof_insulation"):
            add(code, q, f"{a:g} / cos({v['slope']:g}°)")
    elif k == "gutter":
        add(k, l, f"{l:g} m")
    elif k == "facade":
        for code in ("facade_insulation", "facade_cover"):
            add(code, a, f"{a:g} m²")
    elif k == "cable":
        add(k, (l + v["vertical"]) * v["runs"], f"({l:g} + {v['vertical']:g}) × {v['runs']:g}")
    elif k == "pipe":
        add(k, l + v["vertical"], f"{l:g} + {v['vertical']:g}")
    elif k == "quantity":
        add("custom", v["quantity"], f"Cetvel: {v['quantity']:g} {element.get('unit','m²')}")
    return {"rows": values, "issues": [], "formula": "\n".join(trace) + "\n" + spec.note, "params": params}


def approve(project, element):
    result = evaluate(project, element)
    if result["issues"]:
        raise ValueError("\n".join(result["issues"]))
    if not element.get("floor", "").strip():
        raise ValueError("Kat / bölge adı gerekli.")
    if not element.get("source", {}).get("description", "").strip():
        raise ValueError("Ölçünün kaynağını belirtin.")
    if element.get("source", {}).get("scale_pending"):
        raise ValueError("Önce kaynak çizimin birimini doğrulayın.")
    element["approved_hash"] = signature(project, element)
    record(project, "Metraj onaylandı", element["name"])


def is_approved(project, element):
    return bool(element.get("approved_hash")) and element["approved_hash"] == signature(project, element)


def blank_rate(code, label, unit, currency):
    return dict(
        code=code,
        name=label,
        unit=unit,
        currency=currency,
        price=None,
        labor=None,
        equipment=None,
        waste=0.0,
        source="",
        date="",
        confirmed=False,
    )


def rate_issues(rate, unit, currency):
    errors = []
    if not rate:
        return ["Birim fiyat eksik"]
    if rate.get("unit") != unit:
        errors.append("Fiyat birimi uyuşmuyor")
    if rate.get("currency") != currency:
        errors.append("Para birimi uyuşmuyor")
    for key, label in [("price", "Malzeme"), ("labor", "İşçilik"), ("equipment", "Ekipman")]:
        if rate.get(key) is None:
            errors.append(label + " fiyatı eksik")
        else:
            finite(rate[key], label)
    waste = finite(rate.get("waste", 0), "Fire")
    if waste > 100:
        errors.append("Fire %100 üstünde")
    if not rate.get("source", "").strip():
        errors.append("Fiyat kaynağı eksik")
    try:
        date.fromisoformat(rate.get("date", ""))
    except (TypeError, ValueError):
        errors.append("Fiyat tarihi eksik / geçersiz")
    if not rate.get("confirmed"):
        errors.append("Fiyat onayı eksik")
    return errors


def price_quantity(net, rate):
    waste = rate["waste"] / 100
    order = net * (1 + waste)
    mat = money(order * rate["price"])
    labor = money(net * rate["labor"])
    equipment = money(net * rate["equipment"])
    return dict(
        order=order,
        material_total=mat,
        labor_total=labor,
        equipment_total=equipment,
        waste_total=money(mat - money(net * rate["price"])),
        total=money(mat + labor + equipment),
    )


def sync_architectural_rates(project):
    rates = state(project)["rates"]
    for row in cost_rows(project):
        if not row.get("room_id"):
            continue
        code = "arch:" + row["room_id"] + ":" + row["kind"]
        origin = hashlib.sha256(
            json.dumps(
                [row["material"], row["unit"], row["price"], row["labor_price"], row["waste"]], ensure_ascii=False
            ).encode()
        ).hexdigest()
        current = rates.get(code)
        if current is None or (current.get("origin") and current["origin"] != origin):
            rate = blank_rate(code, row["material"], row["unit"], project.currency)
            rate.update(
                price=row["price"],
                labor=row["labor_price"],
                equipment=0.0,
                waste=row["waste"],
                source="Mimari malzeme kütüphanesi",
                origin=origin,
            )
            rates[code] = rate


def all_rows(project):
    sync_architectural_rates(project)
    s = state(project)
    rows = []
    seen = set()
    for element in s["elements"]:
        if element.get("excluded"):
            continue
        base = dict(
            element_id=element["id"],
            floor=element["floor"],
            system=element["system"],
            room=element["name"],
            group=element["group"],
            source=element.get("source", {}).get("description", ""),
            approved=is_approved(project, element),
        )
        token = (element.get("source", {}).get("document_id"), element.get("source", {}).get("handle"), element["kind"])
        duplicate = bool(token[0] and token[1] and token in seen)
        seen.add(token)
        try:
            calc = evaluate(project, element)
        except (ValueError, KeyError, TypeError) as error:
            calc = {"rows": [], "issues": [str(error)], "formula": ""}
        if not calc["rows"]:
            rows.append(
                dict(
                    base,
                    kind=element["name"],
                    code="",
                    unit="",
                    net=None,
                    formula=calc["formula"],
                    issues=calc["issues"],
                    rate=None,
                    total=None,
                    order=None,
                    material_total=None,
                    labor_total=None,
                    equipment_total=None,
                    waste_total=None,
                )
            )
            continue
        for quantity in calc["rows"]:
            row = dict(base, **quantity)
            rate = s["rates"].get(row["code"])
            row["rate"] = rate
            problems = []
            if not base["approved"]:
                problems.append("Metraj onayı gerekli")
            if duplicate:
                problems.append("Aynı kaynak eleman tekrar eklenmiş")
            problems.extend(rate_issues(rate, row["unit"], project.currency))
            row["issues"] = problems
            row.update(
                price_quantity(row["net"], rate)
                if not problems
                else dict(
                    order=None,
                    material_total=None,
                    labor_total=None,
                    equipment_total=None,
                    waste_total=None,
                    total=None,
                )
            )
            rows.append(row)
    # Architectural finishes stay in one place; no second import of room prices.
    rooms = {r.id: r for r in project.rooms}
    for original in cost_rows(project):
        r = rooms.get(original.get("room_id"))
        problems = []
        if r:
            pg = project.pages[r.page]
            if not (r.confirmed and r.openings_reviewed and pg.scale_confirmed):
                problems.append("Mimari metraj kontrolü gerekli")
            from cad_analysis import notes_reviewed

            if not notes_reviewed(pg, r):
                problems.append("Çizim notları / geometri karşılaştırması kontrol edilmeli")
            if original["kind"] in ("Duvar boyası", "Duvar seramiği"):
                problems.extend(measure(project, r)["issues"])
        else:
            problems.append("Eski ek gideri V2 cetveline taşıyıp onaylayın")
        if original.get("issue"):
            problems.append(original["issue"])
        elif original["net"] is None:
            problems.append("Miktar eksik")
        # Explicit V2 price review is required for migrated finish prices.
        code = "arch:" + str(r.id if r else original["kind"]) + ":" + original["kind"]
        rate = s["rates"].get(code)
        quantity_approved = not problems
        problems.extend(rate_issues(rate, original["unit"], project.currency))
        row = dict(
            original,
            element_id=r.id if r else "",
            system="Mimari",
            group=GROUPS[2],
            source="Mimari mahal / " + original.get("floor", ""),
            approved=quantity_approved,
            code=code,
            rate=rate,
            formula="Mahal net metrajı × tekrar; malzeme firesi yalnız malzemeye uygulanır.",
            issues=problems,
        )
        row.update(
            price_quantity(original["net"], rate)
            if not problems
            else dict(
                order=None, material_total=None, labor_total=None, equipment_total=None, waste_total=None, total=None
            )
        )
        rows.append(row)
    return rows


def scope_signature(project, group):
    elements = [(e["id"], signature(project, e)) for e in state(project)["elements"] if e["group"] == group]
    rooms = []
    if group == GROUPS[2]:
        for r in project.rooms:
            data = asdict(r)
            data["finishes"] = [a.kind for a in r.finishes]
            page = project.pages[r.page]
            rooms.append(
                (
                    data,
                    page.factor,
                    page.scale_confirmed,
                    [asdict(o) for o in page.openings],
                    project.height,
                    project.door_height,
                    project.window_height,
                    project.window_sill,
                )
            )
    return hashlib.sha256(
        json.dumps([elements, rooms], sort_keys=True, ensure_ascii=False, allow_nan=False).encode()
    ).hexdigest()


def set_scope(project, group, status, reason=""):
    if group not in GROUPS or status not in ("review", "complete", "excluded"):
        raise ValueError("Geçersiz kapsam.")
    if status == "excluded" and not reason.strip():
        raise ValueError("Kapsam dışı bırakma nedenini yazın.")
    state(project)["scope"][group] = {"status": status, "reason": reason, "signature": scope_signature(project, group)}
    record(project, "Kapsam " + status, group + ": " + reason)


def checklist(project, rows=None):
    s = state(project)
    items = []
    rows = all_rows(project) if rows is None else rows
    for i, pg in enumerate(project.pages):
        if pg.analysis.get("unresolved"):
            items.append(pg.name + ": sınırı bulunamayan mahal etiketleri var")
        if any(p.get("status") == "proposal" for p in pg.analysis.get("opening_proposals", [])):
            items.append(pg.name + ": kapı / pencere adaylarını kabul edin veya eleyin")
        if pg.analysis.get("unlabeled_candidates"):
            from cad_analysis import region_signature

            if pg.analysis.get("regions_review_hash") != region_signature(
                pg, [r for r in project.rooms if r.page == i]
            ):
                items.append(pg.name + ": etiketsiz kapalı bölgeleri kontrol edin")
    if not rows:
        items.append("Metraj bulunmuyor. Proje veya cetvel yükleyin.")
    for doc in s["documents"]:
        if not doc.get("warnings_reviewed") and (
            doc.get("warnings") or doc.get("status", "").startswith("Belge kaydedildi")
        ):
            items.append(doc["name"] + ": kaynakta okunamayan / eşlenmeyen bilgiler var; kaynak kontrolünü tamamlayın")
    for group in GROUPS:
        entry = s["scope"].get(group, {})
        if entry.get("status") not in ("complete", "excluded"):
            items.append(group + ": kapsam kontrolü gerekli")
        elif entry.get("signature") != scope_signature(project, group):
            items.append(group + ": kalemler değişti; kapsamı yeniden kontrol edin")
        elif entry.get("status") == "complete" and not any(r["group"] == group for r in rows):
            items.append(group + ": tamamlandı denmesine rağmen metraj yok")
        elif entry.get("status") == "excluded" and any(r["group"] == group for r in rows):
            items.append(group + ": kapsam dışı bölümde etkin kalem var")
    for e in s["elements"]:
        if e.get("excluded") and not e.get("exclusion_reason", "").strip():
            items.append(e["name"] + ": dışlama nedeni eksik")
    for row in rows:
        items.extend(row["floor"] + " / " + row["room"] + ": " + problem for problem in row["issues"])
    c = s["cost"]
    if not c.get("confirmed"):
        items.append("Genel gider, şantiye, kâr ve KDV ayarlarını onaylayın")
    for key in ("general_percent", "profit_percent", "vat_percent", "site_fixed"):
        try:
            n = finite(c.get(key), key)
            if key.endswith("percent") and n > 100:
                items.append("Proje oranı %100 üstünde: " + key)
        except ValueError:
            items.append("Maliyet ayarı geçersiz: " + key)
    return list(dict.fromkeys(items))


def summary(project, rows=None):
    rows = all_rows(project) if rows is None else rows
    c = state(project)["cost"]
    missing = checklist(project, rows)
    base = money(sum(r["total"] for r in rows if r["total"] is not None))
    general = money(base * finite(c.get("general_percent", 0), "Genel gider") / 100)
    site = finite(c.get("site_fixed", 0), "Şantiye gideri")
    profit = money((base + general + site) * finite(c.get("profit_percent", 0), "Kâr") / 100)
    before_tax = money(base + general + site + profit)
    tax = money(before_tax * finite(c.get("vat_percent", 0), "KDV") / 100)
    return dict(
        base=base,
        general=general,
        site=site,
        profit=profit,
        tax=tax,
        known_total=money(before_tax + tax),
        total=None if missing else money(before_tax + tax),
        pending=sum(r["total"] is None for r in rows),
        issues=missing,
        rows=len(rows),
        material=money(sum(r["material_total"] or 0 for r in rows)),
        labor=money(sum(r["labor_total"] or 0 for r in rows)),
        equipment=money(sum(r["equipment_total"] or 0 for r in rows)),
        waste=money(sum(r["waste_total"] or 0 for r in rows)),
    )


def validate(project):
    s = state(project)
    if not s["systems"] or any(x not in SYSTEMS for x in s["systems"]):
        raise ValueError("Geçersiz yapı sistemi.")
    ids = set()
    for e in s["elements"]:
        if e["id"] in ids:
            raise ValueError("Tekrarlanan metraj kimliği.")
        ids.add(e["id"])
        if e["kind"] not in SPECS or e["group"] not in GROUPS + (OTHER_GROUP,) or e["system"] not in SYSTEMS:
            raise ValueError("Geçersiz yapı kalemi.")
        # Missing dimensions are allowed in a draft; invalid ones never are.
        evaluate(project, e)
    for rate in s["rates"].values():
        rate_issues(rate, rate.get("unit"), project.currency)
    c = s["cost"]
    for key in ("general_percent", "site_fixed", "profit_percent", "vat_percent"):
        n = finite(c.get(key), key)
        if key.endswith("percent") and n > 100:
            raise ValueError("Proje oranı %0–100 arasında olmalı.")


def cost_group_rows(rows, by_room=False):
    groups = {}
    for r in rows:
        identity = r.get("room_id") or r.get("element_id") or r["room"]
        key = (r["floor"], identity) if by_room else (r["floor"], "")
        g = groups.setdefault(
            key,
            dict(
                floor=r["floor"],
                identity=key[1],
                name=r["room"] if by_room else r["floor"],
                total=0.0,
                material=0.0,
                labor=0.0,
                equipment=0.0,
                pending=0,
            ),
        )
        if r["total"] is None:
            g["pending"] += 1
        else:
            for target, source in [
                ("total", "total"),
                ("material", "material_total"),
                ("labor", "labor_total"),
                ("equipment", "equipment_total"),
            ]:
                g[target] = money(g[target] + r[source])
    return list(groups.values())
