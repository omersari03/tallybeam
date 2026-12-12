# TallyBeam Windows package

Build `build_installer.py --output <absolute-exe-path> --build-dir <scratch-folder>`
with Python 3.13. The runtime is read from the existing per-user installation by
default; `--runtime` selects another complete runtime. No downloads occur.
The Windows .NET Framework compiler builds the native launcher, setup and
uninstaller. The application is for Windows 10/11 x64.

The installer is one executable with a SHA-256 checked, embedded ZIP. It needs
1.6 GB free space during extraction. Each upgrade retains the previous app and
runtime in `backups` inside the installation folder. The user's data profile is never
changed by installation or its isolated startup check.

New installations use `%LOCALAPPDATA%/Programs/TallyBeam` and keep data in
`%LOCALAPPDATA%/TallyBeam`. Installations made under the former name stay in
`Programs/OmerMetraj` with data in `OmerMetrajData` and are upgraded in place. The
ownership marker, uninstall registry key and `maskmetraj:` link protocol keep their
old identifiers for the same reason. Only old shortcuts targeting this installation
are replaced.

For an isolated smoke installation run:

    TallyBeam_Setup_2.3.0.exe --target <new-test-folder> --quiet --no-launch

The installed runtime must be intact (it needs `python313.zip`). If it is not,
pass `--runtime` with the `runtime/` folder extracted from a previous installer's
verified payload.

An alternate target always disables shortcut/registry changes and automatic
launch. Tests must use a folder outside the real installation. No execution
policy, security settings, or administrator permissions are changed.

The startup supervisor validates imports, an isolated database, application
branding, available expert tools, and the real Windows Qt event loop. Failed
startup leaves the previous installation active. Later activation failures
restore prior application files, shortcuts and uninstall metadata. Logs are
retained in `%TEMP%/TallyBeam-install-*.log` and copied into the installation
after success. The native launcher writes output into per-process
`launcher-<PID>.log` files in the user's profile so concurrent Excel trace links
do not contend for a single open log. No cloud service or API key is required.

`tests/test_installer.py` verifies supervisor deadlines and failure receipts;
`tests/test_native_installer.py` verifies fresh installs, upgrades, rollback,
payload corruption, path validation, and uninstall/reinstall data preservation.

Uninstall removes only distributed files listed in `installed-files.txt`.
User-added files, data, backups, logs and the ownership marker remain. The marker
allows a subsequent reinstall to recognize the retained application folder.

`make_icon.py` redraws `desktop/assets/brand.ico`, `.png` and `.svg`.
