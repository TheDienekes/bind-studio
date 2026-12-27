"""Inno Setup's wizard wants BMP pictures: converts the two PNGs that
tools/make-icon.js draws.   pip install pillow   then   python tools\\make_icon.py"""
import os

from PIL import Image

ASSETS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets")
for name in ("setup-side", "setup-corner"):
    Image.open(os.path.join(ASSETS, name + ".png")).convert("RGB").save(os.path.join(ASSETS, name + ".bmp"))
    print("wrote", name + ".bmp")
