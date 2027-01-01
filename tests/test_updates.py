"""New versions from GitHub: what is offered, and that only the real file is run."""

import functools
import hashlib
import http.server
import json
import os
import re
import tempfile
import threading
import unittest
from unittest import mock

from bindstudio import app, updates

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def release(tag, pre=False, draft=False, data=b"x", **asset):
    name = f"BindStudio-Setup-{tag.lstrip('v')}.exe"
    return {"tag_name": tag, "prerelease": pre, "draft": draft, "assets": [
        {"name": "notes.txt"},
        {"name": name, "size": len(data), "digest": "sha256:" + hashlib.sha256(data).hexdigest(),
         "browser_download_url": f"{updates.DOWNLOADS}{tag}/{name}", **asset}]}


class TestVersions(unittest.TestCase):
    def test_order(self):
        rising = ["1.2.1", "1.3.0-alpha", "1.3.0-beta.2", "1.3.0-beta.10", "1.3.0", "1.3.1", "1.10.0", "2.0.0"]
        self.assertEqual(sorted(reversed(rising), key=updates.order), rising)
        self.assertEqual(updates.order("v1.3.0"), updates.order("1.3.0"))
        for bad in ("", None, "latest", "1.3", "1.3.0/..", "1.3.0-", "1.3.0\n"):
            self.assertIsNone(updates.order(bad), bad)

    def test_every_place_has_the_same_version(self):
        read = lambda *p: open(os.path.join(HERE, *p), encoding="utf-8").read()
        plain = app.APP_VERSION.split("-")[0]
        self.assertIsNotNone(updates.order(app.APP_VERSION))
        self.assertIn(f'#define AppVersion "{app.APP_VERSION}"', read("installer", "BindStudio.iss"))
        info = read("installer", "version.txt")
        self.assertEqual(set(re.findall(r'Version", "([^"]+)"', info)), {plain})
        self.assertTrue(os.path.isfile(os.path.join(HERE, "docs", "releases", app.APP_VERSION + ".md")), "release notes")
        self.assertEqual(info.count(f"({plain.replace('.', ', ')}, 0)"), 2)


class TestOffer(unittest.TestCase):
    def pick(self, *releases, have="1.3.0", tests=False):
        best = updates.newest(list(releases), have, tests)
        return best and best["version"]

    def test_newest_stable(self):
        self.assertEqual(self.pick(release("v1.4.0"), release("v1.10.0"), release("v1.9.0")), "1.10.0")
        self.assertIsNone(self.pick(release("v1.3.0"), release("v1.2.1")))

    def test_test_versions_only_for_who_asked(self):
        both = release("v1.4.0-beta.1"), release("v1.5.0", pre=True)
        self.assertIsNone(self.pick(*both))
        self.assertEqual(self.pick(*both, tests=True), "1.5.0")
        self.assertEqual(self.pick(release("v1.4.0-beta.1"), release("v1.4.0"), tests=True), "1.4.0")
        self.assertEqual(self.pick(release("v1.4.0"), have="1.4.0-beta.1"), "1.4.0")

    def test_incomplete_or_foreign_releases_are_skipped(self):
        for bad in (release("v9.0.0", draft=True), release("v9.0.0", digest=None), release("v9.0.0", digest="md5:abc"),
                    release("v9.0.0", name="Other.exe"), release("v9.0.0", size=0), release("v9.0.0", size=updates.BIGGEST + 1),
                    release("v9.0.0", browser_download_url="https://example.com/BindStudio-Setup-9.0.0.exe"),
                    release("nightly"), {}, None, {"tag_name": "v9.0.0", "assets": None}):
            self.assertEqual(self.pick(bad, release("v1.4.0")), "1.4.0", bad)
        self.assertIsNone(updates.newest({"message": "no"}, "1.3.0", False))


class TestUpdate(unittest.TestCase):
    """Against a small web server instead of GitHub."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.web, self.root = os.path.join(self.tmp.name, "web"), os.path.join(self.tmp.name, "data")
        os.makedirs(self.web)

        class Quiet(http.server.SimpleHTTPRequestHandler):
            def log_message(self, *_a): pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=self.web))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_port}/"
        for name, value in (("FEED", base + "feed.json"), ("DOWNLOADS", base)):
            patch = mock.patch.object(updates, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.closed = []
        self.up = updates.Updates(self.root, "1.3.0", lambda: self.closed.append(True))

    def publish(self, tag="v1.4.0", data=b"installer" * 99999, served=None, **kw):
        rel = release(tag, data=data, **kw)
        os.makedirs(os.path.join(self.web, tag), exist_ok=True)
        with open(os.path.join(self.web, tag, rel["assets"][1]["name"]), "wb") as fh:
            fh.write(data if served is None else served)
        with open(os.path.join(self.web, "feed.json"), "w") as fh:
            json.dump([rel], fh)

    def install(self, launch=None):
        started = []
        with mock.patch.object(updates, "installed_copy", return_value=True), \
                mock.patch.object(self.up, "_launch", launch or (lambda path: started.append(open(path, "rb").read()))):
            self.up.install()
            for t in threading.enumerate():
                if getattr(t, "_target", None) == self.up._install:
                    t.join(20)
        return started

    def files(self):
        return sorted(os.listdir(os.path.join(self.root, "updates")))

    def test_downloads_checks_starts_and_closes(self):
        data = b"installer" * 99999
        self.publish(data=data)
        self.up.check()
        self.assertEqual(self.up.view()["offer"]["version"], "1.4.0")
        self.assertEqual(self.install(), [data])
        self.assertEqual(self.closed, [True])
        new = updates.Updates(self.root, "1.4.0", lambda: None)
        with mock.patch.object(updates.os, "remove", side_effect=PermissionError):     # the installer that opened us still runs
            self.assertIn("now version 1.4.0", new.after_update())
            self.assertFalse(new.tidy())
        self.assertTrue(new.tidy())
        self.assertEqual(self.files(), ["settings.json"])
        self.assertIsNone(new.after_update())

    def test_a_changed_file_is_never_started(self):
        for served in (b"evil" + b"installer" * 99999, b"installes" * 99999, b"short"):
            self.publish(served=served)
            self.up.check()
            self.assertEqual(self.install(), [])
            self.assertEqual(self.closed, [])
            self.assertIn("didn't match", self.up.view()["error"])
            self.assertEqual(self.files(), ["settings.json"])

    def test_saying_no_keeps_the_app_open(self):
        def no(_path):
            raise RuntimeError("permission")
        self.publish()
        self.up.check()
        self.install(no)
        self.assertEqual((self.closed, self.up.view()["state"], self.up.view()["error"]), ([], "idle", "permission"))
        self.assertIsNone(self.up.after_update())

    def test_an_update_that_did_not_finish_is_told(self):
        self.publish()
        self.up.check()
        self.install()
        self.assertIn("didn't finish", updates.Updates(self.root, "1.3.0", lambda: None).after_update())

    def test_offline_is_quiet_unless_asked(self):
        with mock.patch.object(updates, "FEED", "http://127.0.0.1:9/"):
            self.up.check(quiet=True)
            self.assertIsNone(self.up.view()["error"])
            self.up.check()
            self.assertIn("can't be reached", self.up.view()["error"])

    def test_choices_are_kept_and_take_effect_at_once(self):
        self.publish("v1.4.0-beta.1")
        self.up.check()
        self.assertIsNone(self.up.view()["offer"])
        self.up.change({"tests": True, "auto": False, "other": 1})
        self.assertEqual(self.up.view()["offer"]["version"], "1.4.0-beta.1")
        again = updates.Updates(self.root, "1.3.0", lambda: None).view()
        self.assertEqual((again["tests"], again["auto"]), (True, False))

    def test_a_copy_without_our_installer_is_not_updated(self):
        self.publish()
        self.up.check()
        self.assertFalse(self.up.view()["can"])
        with self.assertRaises(RuntimeError):
            self.up.install()


if __name__ == "__main__":
    unittest.main()
