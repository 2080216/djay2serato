"""Add or remove "Write djay info to file" in the Explorer right-click menu.

Only touches keys under HKEY_CURRENT_USER\\Software\\Classes (this user, no admin rights).
On Windows 11 the entry is under "Show more options".
"""
from __future__ import annotations

import os
import sys

from .tags import SUPPORTED

KEY_NAME = "djay2serato"
FILE_LABEL = "Write djay info to file"
FOLDER_LABEL = "Write djay info to files in this folder"
CLASSES = r"Software\Classes"


def _menu_keys(base: str = CLASSES) -> list[tuple[str, str]]:
    keys = [(rf"{base}\SystemFileAssociations\{ext}\shell\{KEY_NAME}", FILE_LABEL)
            for ext in sorted(SUPPORTED)]
    keys.append((rf"{base}\Directory\shell\{KEY_NAME}", FOLDER_LABEL))
    return keys


def command() -> str:
    """The command Explorer runs; %1 is the clicked file or folder."""
    if getattr(sys, "frozen", False):                       # packaged djay2serato.exe
        return f'"{sys.executable}" --from-menu "%1"'
    exe = sys.executable
    pyw = os.path.join(os.path.dirname(exe), "pythonw.exe")  # no console window
    if os.path.exists(pyw):
        exe = pyw
    gui = os.path.join(os.path.dirname(os.path.abspath(__file__)), "gui.py")
    return f'"{exe}" "{gui}" --from-menu "%1"'


def install(base: str = CLASSES) -> None:
    import winreg
    cmd = command()
    icon = sys.executable if getattr(sys, "frozen", False) else None
    for key, label in _menu_keys(base):
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key) as k:
            winreg.SetValueEx(k, None, 0, winreg.REG_SZ, label)
            winreg.SetValueEx(k, "MultiSelectModel", 0, winreg.REG_SZ, "Player")
            if icon:
                winreg.SetValueEx(k, "Icon", 0, winreg.REG_SZ, icon)
            else:
                try:
                    winreg.DeleteValue(k, "Icon")      # left by an earlier djay2serato.exe
                except OSError:
                    pass
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key + r"\command") as k:
            winreg.SetValueEx(k, None, 0, winreg.REG_SZ, cmd)


def uninstall(base: str = CLASSES) -> None:
    import winreg
    for key, _ in _menu_keys(base):
        for sub in (key + r"\command", key):
            try:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, sub)
            except FileNotFoundError:
                pass


def installed(base: str = CLASSES) -> bool:
    import winreg
    try:
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CURRENT_USER, rf"{base}\Directory\shell\{KEY_NAME}"))
        return True
    except OSError:
        return False


def refresh(base: str = CLASSES) -> bool:
    """If the menu is installed but runs another copy of djay2serato, or lacks a file type
    this copy supports, point it at this copy. Returns True if it changed anything."""
    import winreg
    if not installed(base):
        return False
    cmd = command()
    for key, _ in _menu_keys(base):
        try:
            current = winreg.QueryValue(winreg.HKEY_CURRENT_USER, key + r"\command")
        except OSError:
            current = None
        if current != cmd:
            install(base)
            return True
    return False
