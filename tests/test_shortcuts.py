import os
import subprocess
import sys
import tempfile
import unittest

from djay2serato import shortcuts


def read_lnk(path):
    ps = ("$l = (New-Object -ComObject WScript.Shell).CreateShortcut($env:LNK_PATH); "
          "$l.TargetPath; $l.Arguments; $l.IconLocation")
    out = subprocess.run(["powershell", "-NoProfile", "-Command", ps], env=dict(os.environ, LNK_PATH=path),
                         capture_output=True, text=True, check=True).stdout
    return out.splitlines()


@unittest.skipUnless(sys.platform == "win32", "Windows shortcuts")
class ShortcutTest(unittest.TestCase):
    def test_python_shortcut_runs_the_window(self):
        with tempfile.TemporaryDirectory() as tmp:
            made = shortcuts.create(folders=[tmp])
            self.assertEqual(made, [os.path.join(tmp, "djay2serato.lnk")])
            target, args, icon = read_lnk(made[0])
            self.assertTrue(target.lower().endswith(("pythonw.exe", "python.exe")))
            self.assertTrue(args.endswith('gui.py"'))
            self.assertIn("djay2serato.ico", icon)

    def test_exe_shortcut(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = os.path.join(tmp, "djay2serato.exe")
            open(exe, "wb").close()
            made = shortcuts.create(folders=[os.path.join(tmp, "Start")], exe=exe)
            target, args, icon = read_lnk(made[0])
            self.assertEqual(target.lower(), exe.lower())
            self.assertEqual(args, "")
            self.assertEqual(icon.lower(), exe.lower() + ",0")

    def test_update_existing_repoints_old_shortcut_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            old_exe = os.path.join(tmp, "old", "djay2serato.exe")
            os.makedirs(os.path.dirname(old_exe))
            open(old_exe, "wb").close()
            have, missing = os.path.join(tmp, "Desktop"), os.path.join(tmp, "Start")
            shortcuts.create(folders=[have], exe=old_exe)
            changed = shortcuts.update_existing(folders=[have, missing])
            self.assertEqual(changed, [os.path.join(have, "djay2serato.lnk")])
            self.assertFalse(os.path.exists(os.path.join(missing, "djay2serato.lnk")))
            target, args, _ = read_lnk(changed[0])
            self.assertTrue(target.lower().endswith(("pythonw.exe", "python.exe")))
            self.assertTrue(args.endswith('gui.py"'))
            self.assertEqual(shortcuts.update_existing(folders=[have]), [])   # already this copy


if __name__ == "__main__":
    unittest.main()
