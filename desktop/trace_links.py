"""Safe local report-to-project navigation; a link never executes a command."""

from pathlib import PureWindowsPath, Path
from urllib.parse import urlsplit, parse_qs, urlencode
import re, os


def make_link(project_path, identity, kind="room"):
    if kind not in ("room", "element") or not re.fullmatch(r"[a-f0-9]{16,64}", identity):
        raise ValueError("Geçersiz kaynak kimliği.")
    p = str(project_path)
    if "\x00" in p or '"' in p or PureWindowsPath(p).suffix.lower() != ".metraj":
        raise ValueError("Bağlantı için kaydedilmiş .metraj projesi gerekli.")
    return "maskmetraj://select?" + urlencode({"project": p, "id": identity, "kind": kind})


def parse_link(value):
    if len(value) > 8192 or any(ord(c) < 32 for c in value) or '"' in value:
        raise ValueError("Geçersiz rapor bağlantısı.")
    u = urlsplit(value)
    if u.scheme != "maskmetraj" or u.netloc != "select" or u.path not in ("", "/") or u.fragment:
        raise ValueError("Desteklenmeyen rapor bağlantısı.")
    q = parse_qs(u.query, strict_parsing=True)
    if set(q) != {"project", "id", "kind"} or any(len(v) != 1 for v in q.values()):
        raise ValueError("Eksik / tekrarlanan bağlantı bilgisi.")
    p, identity, kind = q["project"][0], q["id"][0], q["kind"][0]
    make_link(p, identity, kind)
    win = PureWindowsPath(p)
    # Network shares are not silently accessed by clicking a report link.
    if p.startswith(("\\\\", "//")) or any(ord(c) < 32 for c in p):
        raise ValueError("Bağlantı yerel bir proje dosyasına işaret etmeli.")
    if not win.is_absolute() and not Path(p).is_absolute():
        raise ValueError("Projenin tam dosya yolu gerekli.")
    if ".." in win.parts or ".." in Path(p).parts:
        raise ValueError("Geçersiz proje yolu.")
    return {"path": p, "id": identity, "kind": kind}


def finalize_xlsx_links(path):
    # XlsxWriter validates only built-in URL schemes. Keep native OOXML external
    # hyperlink relationships; replace our reserved transport marker after close.
    import zipfile

    path = Path(path)
    tmp = path.with_name(path.name + ".links.tmp")
    with zipfile.ZipFile(path) as src, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as dst:
        for info in src.infolist():
            data = src.read(info.filename)
            if info.filename.endswith(".rels"):
                data = data.replace(b"https://maskmetraj.invalid/select?", b"maskmetraj://select?")
            dst.writestr(info, data)
    os.replace(tmp, path)


def transport_link(uri):
    return uri.replace("maskmetraj://select?", "https://maskmetraj.invalid/select?", 1)
