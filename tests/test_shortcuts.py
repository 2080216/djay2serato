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


if __name__ == "__main__":
    unittest.main()
