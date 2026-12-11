# Build dist\djay2serato.exe (one file, no console, no Python needed to run it).
# Usage:  powershell -ExecutionPolicy Bypass -File packaging\build_exe.ps1 [-Python path\to\python.exe]
# The Python used needs:  pip install pyinstaller "mutagen>=1.47"
param([string]$Python = "py")
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
$version = (& $Python -c "import sys; sys.path.insert(0, r'$root'); import djay2serato; print(djay2serato.__version__)").Trim()
$parts = ($version.Split(".") + @("0", "0", "0"))[0..3] -join ", "

$build = Join-Path $root "build"
New-Item -ItemType Directory -Force $build | Out-Null
$versionFile = Join-Path $build "version_info.txt"
@"
VSVersionInfo(
  ffi=FixedFileInfo(filevers=($parts), prodvers=($parts)),
  kids=[
    StringFileInfo([StringTable('040904B0', [
      StringStruct('ProductName', 'djay2serato'),
      StringStruct('FileDescription', 'djay2serato: copy djay Pro cues, BPM and key to Serato DJ'),
      StringStruct('FileVersion', '$version'),
      StringStruct('ProductVersion', '$version'),
      StringStruct('OriginalFilename', 'djay2serato.exe'),
      StringStruct('LegalCopyright', 'MIT License')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"@ | Set-Content -Encoding UTF8 $versionFile

$icon = Join-Path $PSScriptRoot "djay2serato.ico"
$theme = Join-Path $root "djay2serato\_theme"
& $Python -m PyInstaller --noconfirm --clean --onefile --windowed `
    --name djay2serato `
    --icon $icon `
    --add-data "$icon;." `
    --add-data "$theme;djay2serato\_theme" `
    --version-file $versionFile `
    --paths $root `
    --distpath (Join-Path $root "dist") `
    --workpath (Join-Path $build "pyinstaller") `
    --specpath $build `
    (Join-Path $PSScriptRoot "app.py")
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }
Get-Item (Join-Path $root "dist\djay2serato.exe") | Select-Object Name, Length, LastWriteTime
