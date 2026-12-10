"""Create "djay2serato" shortcuts on the Desktop and in the Start menu (this user only)."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile

NAME = "djay2serato"
DESCRIPTION = "Copy djay Pro cues, BPM and key into Serato DJ tags"
SETTINGS = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "djay2serato", "settings.json")

_PS = r"""
param([string]$Spec)
$s = Get-Content -Raw -Encoding UTF8 $Spec | ConvertFrom-Json
$shell = New-Object -ComObject WScript.Shell
$made = @()
foreach ($folder in $s.folders) {
    $dir = if ($folder -eq "desktop") { [Environment]::GetFolderPath("Desktop") }
           elseif ($folder -eq "programs") { [Environment]::GetFolderPath("Programs") }
           else { $folder }
    New-Item -ItemType Directory -Force $dir | Out-Null
    $path = Join-Path $dir ($s.name + ".lnk")
    if ($s.only_existing -and -not (Test-Path -LiteralPath $path)) { continue }
    $lnk = $shell.CreateShortcut($path)
    $icon = if ($s.icon) { $s.icon + ",0" } else { $lnk.IconLocation }
    if ($s.only_existing -and $lnk.TargetPath -eq $s.target -and $lnk.Arguments -eq $s.arguments `
        -and $lnk.IconLocation -eq $icon) { continue }
    $lnk.TargetPath = $s.target
    $lnk.Arguments = $s.arguments
    $lnk.WorkingDirectory = $s.workdir
    $lnk.Description = $s.description
    if ($s.icon) { $lnk.IconLocation = $s.icon + ",0" }
    $lnk.Save()
    $made += $path
}
$made -join "`n"
"""


def _package_dir() -> str:
    return os.path.dirname(os.path.abspath(__file__))


def target(exe: str | None = None) -> dict:
    """What the shortcut runs: the packaged exe, or pythonw with gui.py."""
    if exe or getattr(sys, "frozen", False):
        exe = os.path.abspath(exe or sys.executable)
        return {"target": exe, "arguments": "", "workdir": os.path.dirname(exe), "icon": exe}
    py = sys.executable
    pyw = os.path.join(os.path.dirname(py), "pythonw.exe")
    gui = os.path.join(_package_dir(), "gui.py")
    icon = os.path.join(os.path.dirname(_package_dir()), "packaging", "djay2serato.ico")
    return {"target": pyw if os.path.exists(pyw) else py, "arguments": f'"{gui}"',
            "workdir": os.path.dirname(_package_dir()), "icon": icon if os.path.exists(icon) else ""}


def create(folders=("desktop", "programs"), exe: str | None = None, only_existing: bool = False) -> list[str]:
    """Create the shortcuts; folders are "desktop", "programs" (Start menu) or paths.
    With only_existing, just repoint shortcuts that are already there but run another copy.
    Returns the .lnk paths made or changed."""
    spec = dict(target(exe), name=NAME, description=DESCRIPTION, folders=list(folders),
                only_existing=only_existing)
    with tempfile.TemporaryDirectory(prefix="djay2serato-") as tmp:
        script = os.path.join(tmp, "shortcut.ps1")
        data = os.path.join(tmp, "spec.json")
        with open(script, "w", encoding="utf-8-sig") as f:
            f.write(_PS)
        with open(data, "w", encoding="utf-8") as f:
            json.dump(spec, f)
        out = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script, data],
            capture_output=True, text=True, encoding="utf-8",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if out.returncode != 0:
        raise OSError(out.stderr.strip() or "could not create the shortcut")
    return [line for line in out.stdout.splitlines() if line.strip()]


def update_existing(folders=("desktop", "programs"), exe: str | None = None) -> list[str]:
    """Point existing djay2serato shortcuts at this copy (e.g. after downloading a new version)."""
    return create(folders, exe, only_existing=True)


def desktop_shortcut_exists() -> bool:
    try:
        import ctypes
        from ctypes import wintypes
        buf = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
        ctypes.windll.shell32.SHGetFolderPathW(None, 0x0010, None, 0, buf)   # CSIDL_DESKTOPDIRECTORY
        desktop = buf.value
    except Exception:
        desktop = os.path.join(os.path.expanduser("~"), "Desktop")
    return os.path.exists(os.path.join(desktop, NAME + ".lnk"))


def load_settings() -> dict:
    try:
        with open(SETTINGS, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_settings(settings: dict) -> None:
    os.makedirs(os.path.dirname(SETTINGS), exist_ok=True)
    with open(SETTINGS, "w", encoding="utf-8") as f:
        json.dump(settings, f, indent=2)
