# Compatibility entry point. The native uninstaller preserves user-added files
# and performs the same ownership and path checks as the current setup.
$ErrorActionPreference = 'Stop'
$installRoot = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$nativeUninstaller = Join-Path $installRoot 'Uninstall.exe'
$ownershipMarker = Join-Path $installRoot 'install-marker.txt'
if (!(Test-Path -LiteralPath $nativeUninstaller -PathType Leaf) -or
    !(Test-Path -LiteralPath $ownershipMarker -PathType Leaf) -or
    (Get-Content -LiteralPath $ownershipMarker -Raw).Trim() -ne 'MASK-OFF-DESIGN-INSTALL-1') {
    throw 'Güncel kurulum bulunamadı. Windows Yüklü uygulamalar ekranını kullanın.'
}
& $nativeUninstaller
