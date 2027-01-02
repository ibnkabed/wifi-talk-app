# Builds WiFiTalk.exe with the C# compiler that ships with Windows (.NET Framework 4). No SDK to install.
# Run:  pwsh -File "WiFi Talk Desktop\windows\build.ps1"
$ErrorActionPreference = 'Stop'
$here = $PSScriptRoot
$csc = "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
$refs = '/r:System.dll', '/r:System.Core.dll', '/r:System.Drawing.dll', '/r:System.Windows.Forms.dll', '/r:System.Web.Extensions.dll'
$src = Join-Path $here 'WiFiTalk.cs'
$exe = Join-Path $here 'WiFiTalk.exe'
$manifest = "/win32manifest:$(Join-Path $here 'WiFiTalk.manifest')"
$icon = "/win32icon:$(Join-Path $here 'wifitalk.ico')"
$tray = "/resource:$(Join-Path $here 'wifitalk-tray.ico'),WiFiTalk.tray.ico"

# A changed source never gets the version of the last Release (skipped where Python or the Git history is missing).
if (Get-Command python -ErrorAction SilentlyContinue) {
    python "$here\..\..\ci\version_guard.py" build Windows
    if ($LASTEXITCODE -eq 1) { exit 1 }
}
& $csc /nologo /target:winexe /optimize+ /platform:anycpu $refs $manifest $icon $tray "/out:$exe" $src
if ($LASTEXITCODE) { exit 1 }
'built: ' + $exe
