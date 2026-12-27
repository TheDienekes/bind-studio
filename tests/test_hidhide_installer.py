"""What the installer does with HidHide: only our own entry, and never an error."""

import unittest
from unittest import mock

from bindstudio import hidhide

ME = r"C:\Program Files\Bind Studio\BindStudio.exe"


class TestForInstaller(unittest.TestCase):
    def run_it(self, allow, listed=(), inverse=False, cli="HidHideCLI.exe", fail=False):
        calls = []

        def fake(_cli, *args, **_kw):
            if fail:
                raise OSError("no driver yet")
            if args[0] == "--app-list":
                return "\n".join(f'--app-reg "{a}"' for a in listed)
            if args[0] == "--inv-state":
                return "--inv-on" if inverse else "--inv-off"
            calls.append(args)
            return ""

        with mock.patch.object(hidhide, "find_cli", return_value=cli), mock.patch.object(hidhide, "_run", fake), \
                mock.patch.object(hidhide, "this_process_image", return_value=ME):
            self.assertEqual(hidhide.for_installer(allow), 0)
        return calls

    def test_install_allows_us_once(self):
        self.assertEqual(self.run_it(True, listed=[r"C:\other.exe"]), [("--app-reg", ME)])
        self.assertEqual(self.run_it(True, listed=[ME]), [])

    def test_inverse_mode_keeps_us_off_the_block_list(self):
        self.assertEqual(self.run_it(True, inverse=True), [])
        self.assertEqual(self.run_it(True, listed=[ME], inverse=True), [("--app-unreg", ME)])

    def test_uninstall_takes_only_us_off(self):
        self.assertEqual(self.run_it(False, listed=[ME, r"C:\other.exe"]), [("--app-unreg", ME)])
        self.assertEqual(self.run_it(False), [])

    def test_never_stops_an_install(self):
        self.assertEqual(self.run_it(True, cli=None), [])
        self.assertEqual(self.run_it(True, fail=True), [])


if __name__ == "__main__":
    unittest.main()
