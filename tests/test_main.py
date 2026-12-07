import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from djay2serato import __main__ as cli
from djay2serato.djay import Track


class SelectTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = self.tmp.name
        self.a = os.path.join(root, "Crate", "a.mp3")
        self.b = os.path.join(root, "Crate", "Sub", "b.m4a")
        self.c = os.path.join(root, "Crate2", "c.mp3")
        self.outside = os.path.join(root, "not in djay.mp3")
        for p in (self.a, self.b, self.c, self.outside):
            os.makedirs(os.path.dirname(p), exist_ok=True)
            open(p, "wb").close()
        self.tracks = [Track("1", self.a), Track("2", self.b), Track("3", self.c), Track("4", None)]

    def tearDown(self):
        self.tmp.cleanup()

    def paths(self, tracks):
        return [t.path for t in tracks]

    def test_no_filter_keeps_everything(self):
        self.assertEqual(cli.select(self.tracks), self.tracks)

    def test_folder_includes_subfolders_but_not_similar_names(self):
        crate = os.path.dirname(self.a)
        self.assertEqual(self.paths(cli.select(self.tracks, paths=[crate])), [self.a, self.b])

    def test_file_match_is_case_insensitive(self):
        got = cli.select(self.tracks, paths=[self.c.upper()])
        self.assertEqual(self.paths(got), [self.c])

    def test_reports_dropped_file_not_in_library(self):
        with mock.patch("builtins.print") as pr:
            got = cli.select(self.tracks, paths=[self.outside, self.a])
        self.assertEqual(self.paths(got), [self.a])
        pr.assert_called_once()
        self.assertIn("NOT IN DJAY", pr.call_args.args[0])


class AskTest(unittest.TestCase):
    def _main(self, answer, changed=2):
        calls = []

        def fake_run(tracks, args):
            calls.append(args.apply)
            return 0, {"changed": changed}

        with mock.patch.object(cli.djay, "load_tracks", return_value=[]), \
             mock.patch.object(cli, "run", side_effect=fake_run), \
             mock.patch.object(cli, "_confirm", return_value=answer), \
             mock.patch("builtins.print"):
            cli.main(["--ask"])
        return calls

    def test_yes_writes_after_dry_run(self):
        self.assertEqual(self._main(True), [False, True])

    def test_no_only_dry_run(self):
        self.assertEqual(self._main(False), [False])

    def test_nothing_to_change_does_not_ask(self):
        with mock.patch.object(cli, "_confirm") as confirm:
            with mock.patch.object(cli.djay, "load_tracks", return_value=[]), \
                 mock.patch.object(cli, "run", return_value=(0, {"changed": 0})), \
                 mock.patch("builtins.print"):
                cli.main(["--ask"])
        confirm.assert_not_called()

    def test_confirm_never_true_without_a_terminal(self):
        with mock.patch("sys.stdin", SimpleNamespace(isatty=lambda: False)):
            self.assertFalse(cli._confirm("?"))


if __name__ == "__main__":
    unittest.main()
