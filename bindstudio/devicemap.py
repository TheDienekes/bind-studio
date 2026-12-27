"""A photo of a controller with its buttons marked on it.

One folder per device you own, in ``bindstudio/devices/maps/<ROLE>``:

* ``photo.jpg``  the picture. Saved again by the app first, so it carries no
                 location or camera data.
* ``map.json``   where things are: ``spots``, each a place on the picture (0 to
                 1 across and down), the part's name, and the controls there.

A control is written down by where it lives in the controller's report
("b18.0" = byte 18, bit 0), not by its number. So a map survives teaching the
buttons in another order, and it fits anybody with the same model.

A ``.bindstudio-device`` file is that folder plus the learned layout and the
names of the controls, zipped. There is no serial number in it.
"""

from __future__ import annotations

import base64
import json
import os
import re
import shutil
import zipfile
from typing import Dict, List, Optional, Tuple

from bindstudio.engine.layout import ReportLayout
from bindstudio.overlay import write_json

FORMAT = 1
EXT = ".bindstudio-device"
MAX_PHOTO = 12 * 1024 * 1024
MAX_JSON = 1024 * 1024
MAX_SPOTS = 200
_KEY = re.compile(r"[ahb]\d{1,3}(\.\d{1,2})?")
_LABEL = re.compile(r"(axis|button|hat)\.\d{1,3}")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]+")


def text(value, most: int = 60) -> str:
    return _CONTROL.sub(" ", str(value if value is not None else "")).strip()[:most]


# ------------------------------------------------------------ controls

def _keys(layout) -> Dict[str, Tuple[str, int]]:
    out = {f"a{s.offset}.{s.shift}": ("axis", n) for n, s in layout.axes.items()}
    out.update({f"b{s.byte}.{s.bit}": ("button", n) for n, s in layout.buttons.items()})
    out.update({f"h{s.byte}.{s.shift}": ("hat", n) for n, s in layout.hats.items()})
    return out


def key_of(layout, kind: str, number: int) -> Optional[str]:
    return next((k for k, v in _keys(layout).items() if v == (kind, int(number))), None)


def find(layout, key: str) -> Optional[Tuple[str, int]]:
    """The other way round: (kind, number) in this layout."""
    return _keys(layout).get(key)


def clean_spots(spots) -> List[dict]:
    """Only what belongs in a map, each control in one place only."""
    out, used = [], set()
    for s in (spots if isinstance(spots, list) else [])[:MAX_SPOTS]:
        if not isinstance(s, dict):
            continue
        try:
            x, y = float(s.get("x")), float(s.get("y"))
        except (TypeError, ValueError):
            continue
        if not (0 <= x <= 1 and 0 <= y <= 1):              # also refuses NaN
            continue
        listed = s.get("controls") if isinstance(s.get("controls"), list) else []
        controls = [k for k in dict.fromkeys(str(c) for c in listed) if _KEY.fullmatch(k) and k not in used][:16]
        if controls:
            used.update(controls)
            out.append({"x": round(x, 4), "y": round(y, 4), "name": text(s.get("name")), "controls": controls})
    return out


def spots_out(spots: List[dict], layout) -> List[dict]:
    """For the page: controls as kind and number in this layout. Controls the
    layout does not have are left out, but stay in the file."""
    where = _keys(layout)
    out = []
    for s in spots:
        controls = [{"kind": where[k][0], "number": where[k][1]} for k in s["controls"] if k in where]
        if controls:
            out.append({**s, "controls": controls})
    return out


def spots_in(spots, layout, before: Optional[List[dict]] = None) -> List[dict]:
    """From the page, back to places in the report. ``before``: the stored
    spots, so that what this layout could not show is not lost."""
    back = {v: k for k, v in _keys(layout).items()}
    out = []
    for s in spots if isinstance(spots, list) else []:
        controls = []
        for c in s.get("controls") or []:
            key = back.get((str(c.get("kind")), int(c.get("number") or 0)))
            if key:
                controls.append(key)
        out.append({**s, "controls": controls})
    where = _keys(layout)
    for s in before or []:
        lost = [k for k in s["controls"] if k not in where]
        if lost:
            out.append({**s, "controls": lost})
    return clean_spots(out)


# ------------------------------------------------------------ on disk

def photo_bytes(data_url: str) -> bytes:
    head, _, body = str(data_url).partition(",")
    if head != "data:image/jpeg;base64":
        raise ValueError("that is not a picture this app can keep")
    return check_photo(base64.b64decode(body, validate=True))


def check_photo(raw: bytes) -> bytes:
    if raw[:3] != b"\xff\xd8\xff" or len(raw) > MAX_PHOTO:
        raise ValueError("the picture in there is damaged or far too big")
    return raw


class Maps:
    def __init__(self, folder: str):
        self._dir = folder

    def _path(self, role: str, name: str = "") -> str:
        if not re.fullmatch(r"[A-Z0-9_]{1,24}", role):
            raise ValueError(f"no such device: {role}")
        return os.path.join(self._dir, role, name) if name else os.path.join(self._dir, role)

    def get(self, role: str) -> dict:
        """``{"spots": [...], "rev": n}``; rev changes when the picture does, 0 = no picture."""
        try:
            with open(self._path(role, "map.json"), encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            data = {}
        if not isinstance(data, dict):
            data = {}
        try:
            rev = os.stat(self._path(role, "photo.jpg")).st_mtime_ns // 1000000
        except OSError:
            rev = 0
        return {"spots": clean_spots(data.get("spots")), "rev": rev}

    def photo(self, role: str) -> Optional[bytes]:
        try:
            with open(self._path(role, "photo.jpg"), "rb") as fh:
                return fh.read()
        except OSError:
            return None

    def save(self, role: str, spots: List[dict], photo: Optional[bytes] = None) -> None:
        os.makedirs(self._path(role), exist_ok=True)
        if photo is not None:
            tmp = self._path(role, "photo.tmp")
            with open(tmp, "wb") as fh:
                fh.write(photo)
            os.replace(tmp, self._path(role, "photo.jpg"))
        write_json(self._path(role, "map.json"), {"format": FORMAT, "spots": clean_spots(spots)})

    def remove(self, role: str) -> None:
        shutil.rmtree(self._path(role), ignore_errors=True)


# ------------------------------------------------------------ the shared file

def write_file(path: str, *, vid: int, pid: int, name: str, klass: str, spots: List[dict], photo: Optional[bytes],
               layout, labels: Dict[str, str]) -> str:
    if not path.lower().endswith(EXT):
        path += EXT
    about = {"format": FORMAT, "vid": int(vid), "pid": int(pid), "name": name, "klass": klass,
             "spots": clean_spots(spots), "labels": labels, "layout": layout.to_dict()}
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("device.json", json.dumps(about, indent=1, ensure_ascii=False))
        if photo:
            z.writestr("photo.jpg", photo)
    return path


def read_file(path: str) -> dict:
    """What is in a file from somebody else. Everything is checked; anything
    odd raises ValueError with a sentence for the user."""
    def member(z, name, most):
        info = z.getinfo(name)
        if info.file_size > most:
            raise ValueError("that file is far too big to be a device")
        with z.open(info) as fh:
            raw = fh.read(most + 1)
        if len(raw) > most:
            raise ValueError("that file is far too big to be a device")
        return raw

    try:
        with zipfile.ZipFile(path) as z:
            data = json.loads(member(z, "device.json", MAX_JSON).decode("utf-8"))
            photo = check_photo(member(z, "photo.jpg", MAX_PHOTO)) if "photo.jpg" in z.namelist() else None
        if int(data["format"]) > FORMAT:
            raise ValueError("that file needs a newer Bind Studio")
        vid, pid = int(data["vid"]), int(data["pid"])
        layout = _checked_layout(data.get("layout"))
    except (zipfile.BadZipFile, KeyError, TypeError, AttributeError, UnicodeDecodeError, json.JSONDecodeError, OSError, RuntimeError):
        raise ValueError("that is not a Bind Studio device file") from None
    labels = data.get("labels") if isinstance(data.get("labels"), dict) else {}
    return {"vid": vid, "pid": pid, "name": text(data.get("name")) or "Controller", "photo": photo, "layout": layout,
            "spots": clean_spots(data.get("spots")),
            "labels": {k: text(v) for k, v in labels.items() if _LABEL.fullmatch(str(k)) and text(v)}}


def _checked_layout(data) -> ReportLayout:
    """A layout from outside: right types, and nothing outside a report."""
    layout = ReportLayout.from_dict({**data, "name": "from a shared file"})
    ok = all(0 <= int(a.offset) <= 255 and 1 <= int(a.size) <= 5 and 0 <= int(a.shift) <= 7 and 0 <= int(a.bits) <= 32
             and int(a.lo) != int(a.hi) for a in layout.axes.values())
    ok = ok and all(0 <= int(b.byte) <= 255 and 0 <= int(b.bit) <= 7 for b in layout.buttons.values())
    ok = ok and all(0 <= int(h.byte) <= 255 and 0 <= int(h.shift) <= 7 and 0 < int(h.mask) <= 255 for h in layout.hats.values())
    if not ok or len(layout.axes) > 16 or len(layout.buttons) > 256 or len(layout.hats) > 8:
        raise ValueError("the layout in that file makes no sense")
    return layout
