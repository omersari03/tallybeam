"""Build the offline installer using the locally installed, verified runtime.

No network, pip installs, machine configuration, or live-install writes occur.
The EXE contains a SHA-256 checked ZIP with runtime and application files.
"""

from pathlib import Path
import argparse
import hashlib
import json
import os
import shutil
import struct
import subprocess
import zipfile

HERE = Path(__file__).resolve().parent
SOURCE = HERE.parent
EXCLUDED_DIRS = {"__pycache__", ".git", ".pytest_cache", "packaging", "tests"}


def excluded(path):
    return any(part in EXCLUDED_DIRS for part in path.parts) or path.suffix in {".pyc", ".pyo", ".log", ".bak", ".tmp"}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--runtime", type=Path, default=Path(os.environ["LOCALAPPDATA"]) / "Programs/OmerMetraj/runtime"
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--build-dir", type=Path, required=True)
    args = parser.parse_args()
    runtime, output, build = args.runtime.resolve(), args.output.resolve(), args.build_dir.resolve()
    if not (runtime / "python.exe").is_file():
        raise SystemExit("Complete installed runtime required.")
    output.parent.mkdir(parents=True, exist_ok=True)
    build.mkdir(parents=True, exist_ok=True)
    compiler = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    binaries = {}
    for label, source in [("TallyBeam", "Launcher.cs"), ("Uninstall", "Uninstaller.cs"), ("Setup", "Setup.cs")]:
        target = build / (label + ".exe")
        cmd = [
            str(compiler),
            "/nologo",
            "/target:winexe",
            "/platform:x64",
            "/optimize+",
            "/reference:System.Windows.Forms.dll",
            "/reference:System.Drawing.dll",
            "/reference:System.IO.Compression.dll",
            "/reference:System.IO.Compression.FileSystem.dll",
            "/reference:System.Core.dll",
            "/win32manifest:" + str(HERE / "app.manifest"),
            "/win32icon:" + str(SOURCE / "assets/brand.ico"),
            "/out:" + str(target),
            str(HERE / "Common.cs"),
            str(HERE / source),
        ]
        subprocess.run(cmd, check=True)
        binaries[label] = target
    payload = build / "payload.zip"
    files = []
    with zipfile.ZipFile(payload, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for root, prefix in [(SOURCE, "app"), (runtime, "runtime")]:
            for path in sorted(root.rglob("*")):
                relative = path.relative_to(root)
                if not path.is_file() or excluded(relative):
                    continue
                # This desktop app uses Qt Widgets exclusively. PySide6's QML
                # gallery assets are unused and contain deeply nested image
                # names; omitting them keeps extraction compatible with the
                # classic Windows MAX_PATH limit in deep user-selected paths.
                if prefix == "runtime" and relative.parts[:4] == ("Lib", "site-packages", "PySide6", "qml"):
                    continue
                # pip and scripts are build/install helpers and not needed by the app.
                if prefix == "runtime" and (
                    relative.parts[0] in {"Scripts", "share"}
                    or (len(relative.parts) > 2 and relative.parts[2].startswith("pip"))
                ):
                    continue
                name = prefix + "/" + relative.as_posix()
                archive.write(path, name)
                files.append(name)
        for label in ["TallyBeam", "Uninstall"]:
            name = label + ".exe"
            archive.write(binaries[label], name)
            files.append(name)
        archive.writestr("install-marker.txt", "MASK-OFF-DESIGN-INSTALL-1\n")
        files.extend(["install-marker.txt", "installed-files.txt"])
        archive.writestr("installed-files.txt", "\n".join(sorted(files)) + "\n")
    with payload.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").digest()
    temporary = output.with_suffix(".building.exe")
    with temporary.open("wb") as target, binaries["Setup"].open("rb") as stub, payload.open("rb") as data:
        shutil.copyfileobj(stub, target)
        offset = target.tell()
        shutil.copyfileobj(data, target)
        target.write(struct.pack("<q", offset) + digest + b"TALLYBEAM_PAYLD1")
    temporary.replace(output)
    with output.open("rb") as stream:
        sha256 = hashlib.file_digest(stream, "sha256").hexdigest()
    receipt = {
        "version": "2.3.0",
        "installer": str(output),
        "bytes": output.stat().st_size,
        "sha256": sha256,
        "payload_files": len(files),
        "runtime_source": str(runtime),
        "source": str(SOURCE),
    }
    (build / "build-receipt.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(receipt, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
