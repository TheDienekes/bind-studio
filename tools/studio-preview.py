"""DEV ONLY - fixture builder for tools/studio-smoke.js: glues studio/mock.js in
front of studio/index.html so the guided app can be walked headlessly (jsdom)
with no sticks, no vJoy, no pywebview. Write the output to a temp folder; the
app itself is never meant to run in a browser."""
import re
import sys
import os

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
src = open(os.path.join(ROOT, "bindstudio", "studio", "index.html"), encoding="utf-8").read()
mock = open(os.path.join(ROOT, "bindstudio", "studio", "mock.js"), encoding="utf-8").read()
fixture = open(os.path.join(HERE, "overlay-fixture.json"), encoding="utf-8").read()
viewer = open(os.path.join(ROOT, "bindstudio", "studio", "viewer3d.js"), encoding="utf-8").read()
head = re.search(r"<head>(.*?)</head>", src, re.S).group(1)
body = re.search(r"<body>(.*?)</body>", src, re.S).group(1)
head = re.sub(r"<meta[^>]*>|<title>.*?</title>", "", head, flags=re.S)
head = head.replace("url(fonts/", "url(file://" + os.path.join(ROOT, "bindstudio", "studio", "fonts").replace(os.sep, "/") + "/")
body = body.replace('<script src="viewer3d.js"></script>', "<script>" + viewer.replace("</script", "<\\/script") + "</script>")
photo = open(os.path.join(ROOT, "bindstudio", "studio", "photo.js"), encoding="utf-8").read()
body = body.replace('<script src="photo.js"></script>', "<script>" + photo + "</script>")
out = sys.argv[1]
full = "--full" in sys.argv
page = ("<title>BindStudio preview</title>\n" + head.strip() + "\n<script>window.OVERLAY_FIXTURE = " + fixture + ";</script>\n<script>" + mock + "</script>\n" + body)
if full:
    page = "<!doctype html>\n<html lang=\"en\"><head><meta charset=\"utf-8\">" + page + "</body></html>"
open(out, "w", encoding="utf-8").write(page)
print("wrote", out, len(page), "bytes")
