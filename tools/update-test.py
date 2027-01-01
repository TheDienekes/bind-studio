"""A whole update on Windows, with the real installer. For a throwaway PC only
(.github/workflows/installer.yml): it installs Bind Studio.

    python tools/update-test.py old     make the source an older version that asks this PC instead of GitHub
    (build-installer.cmd)               builds that older version
    python tools/update-test.py run OLD-Setup.exe NEW-Setup.exe

The old app finds the new version, its Update button is pressed, and then the
new version has to be open with the same data."""

import functools
import hashlib
import http.server
import json
import os
import re
import subprocess
import sys
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OLD, PORT = "1.2.9", 8123
EXE = os.path.join(os.environ.get("ProgramFiles", ""), "Bind Studio", "BindStudio.exe")
DATA = os.path.join(os.environ.get("LOCALAPPDATA", ""), "BindStudio")


def old():
    def edit(name, *changes):
        path = os.path.join(ROOT, *name.split("/"))
        text = open(path, encoding="utf-8", newline="").read()
        for pattern, new in changes:
            text, n = re.subn(pattern, lambda _m: new, text)
            assert n, (name, pattern)
        open(path, "w", encoding="utf-8", newline="").write(text)
    edit("bindstudio/app.py", (r'APP_VERSION = "[^"]+"', f'APP_VERSION = "{OLD}"'))
    edit("installer/version.txt", (r"\(\d+, \d+, \d+, 0\)", f"({OLD.replace('.', ', ')}, 0)"), (r'(?<=Version", ")[^"]+', OLD))
    edit("bindstudio/updates.py", (r"(?m)^FEED = .*", f'FEED = "http://127.0.0.1:{PORT}/feed.json"'),
         (r"(?m)^DOWNLOADS = .*", f'DOWNLOADS = "http://127.0.0.1:{PORT}/"'))


def version_of(exe):
    return subprocess.run(["powershell", "-NoProfile", "-Command", f"(Get-Item '{exe}').VersionInfo.FileVersion"],
                          capture_output=True, text=True).stdout.strip()


def tree(folder):
    """The user's own files, without what the app rewrites at every start."""
    found = {}
    for base, _dirs, files in os.walk(folder):
        for f in files:
            path = os.path.join(base, f)
            rel = os.path.relpath(path, folder).replace("\\", "/")
            if rel.startswith("profiles/") or rel == "hosas.toml":
                found[rel] = hashlib.sha256(open(path, "rb").read()).hexdigest()
    return found


def what_is_wrong(log):
    """What the new version is doing instead of working."""
    def say(title, command):
        out = subprocess.run(["powershell", "-NoProfile", "-Command", command], capture_output=True, text=True, timeout=60)
        print(f"--- {title}\n{out.stdout}{out.stderr}")
    say("processes", "Get-CimInstance Win32_Process | Where-Object { $_.Name -match 'BindStudio|msedgewebview2|Setup' } | "
                     "Format-List ProcessId, ParentProcessId, CreationDate, Name, CommandLine")
    say("windows", "Get-Process | Where-Object MainWindowTitle | Format-Table Id, ProcessName, MainWindowTitle, Responding -AutoSize")
    for name, path in (("start-problem.txt", os.path.join(DATA, "start-problem.txt")), ("installer log", log)):
        print("---", name)
        print("".join(open(path, encoding="utf-8-sig", errors="replace").readlines()[-120:]) if os.path.exists(path) else "none")
    from PIL import ImageGrab
    ImageGrab.grab(all_screens=True).save("update-failed.png")
    # the same app, started by hand: is it the update, or does it never open here?
    subprocess.run(["taskkill", "/f", "/t", "/im", "BindStudio.exe"], capture_output=True)
    subprocess.Popen([EXE])
    time.sleep(25)
    print("--- after starting it by hand:", open(os.path.join(DATA, "updates", "settings.json")).read())


def run(old_setup, new_setup):
    new = re.search(r"Setup-(.+)\.exe$", new_setup).group(1)
    web = os.path.join(os.path.dirname(os.path.abspath(new_setup)), "web")
    os.makedirs(os.path.join(web, "v" + new), exist_ok=True)
    data = open(new_setup, "rb").read()
    name = os.path.basename(new_setup)
    open(os.path.join(web, "v" + new, name), "wb").write(data)
    json.dump([{"tag_name": "v" + new, "draft": False, "prerelease": False, "assets": [
        {"name": name, "size": len(data), "digest": "sha256:" + hashlib.sha256(data).hexdigest(),
         "browser_download_url": f"http://127.0.0.1:{PORT}/v{new}/{name}"}]}], open(os.path.join(web, "feed.json"), "w"))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", PORT), functools.partial(http.server.SimpleHTTPRequestHandler, directory=web))
    threading.Thread(target=server.serve_forever, daemon=True).start()

    subprocess.run([old_setup, "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"], check=True, timeout=600)
    print("installed", version_of(EXE))
    assert version_of(EXE) == OLD
    report = os.path.join(web, "report.json")
    subprocess.run([EXE, "--check-start", report], timeout=120)        # the first start fills the data folder
    print(open(report).read())
    before = tree(DATA)
    assert before, "no layouts to compare"

    os.remove(report)
    app = subprocess.Popen([EXE, "--check-update", report])
    try:
        print("the old app ended with", app.wait(400))
    finally:
        print(open(report).read() if os.path.exists(report) else "no report")
        log = os.path.join(DATA, "updates", "install.log")
        print("".join(open(log, encoding="utf-8-sig", errors="replace").readlines()[-60:]) if os.path.exists(log) else "no installer log")
    settings, until = os.path.join(DATA, "updates", "settings.json"), time.time() + 90
    while time.time() < until:                 # the new app takes "installing" out once its page is up
        try:
            left = [f for f in os.listdir(os.path.dirname(settings)) if f.endswith(".exe")]
            if version_of(EXE) == new and "installing" not in json.load(open(settings)) and not left:
                break
        except (OSError, ValueError):
            pass
        time.sleep(2)
    else:
        what_is_wrong(log)
        print(open(settings).read() if os.path.exists(settings) else "no update settings", os.listdir(os.path.dirname(settings)))
        raise SystemExit(f"FAILED: {version_of(EXE)} is installed, and the new version did not open or did not clean up")
    running = subprocess.run(["tasklist", "/fi", "imagename eq BindStudio.exe"], capture_output=True, text=True).stdout
    print(running)
    assert "BindStudio.exe" in running, "the new version is not open"
    after = tree(DATA)
    changed = [k for k in before if after.get(k) != before[k]]
    assert not changed, f"changed by the update: {changed}"
    subprocess.run(["taskkill", "/f", "/im", "BindStudio.exe"], capture_output=True)
    print(f"OK: {OLD} updated itself to {new}, opened again, and {len(before)} layout and settings files are the same")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    old() if sys.argv[1] == "old" else run(*sys.argv[2:4])
