"""Renders store screenshots from the running site (http://localhost:8000 by default) using headless Chrome.
usage: python make-screenshots.py [base_url]"""
import os, subprocess, sys, tempfile
from PIL import Image
BASE = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000"
CH = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "screenshots")
# (folder, css width, css height, scale) -> output pixels = css * scale
DEVICES = {
    "android-phone":        (360, 640, 3),    # 1080x1920
    "android-tablet-7in":   (600, 960, 2),    # 1200x1920
    "android-tablet-10in":  (800, 1280, 2),   # 1600x2560
    "android-tablet-7in-landscape":  (960, 600, 2),    # 1920x1200
    "android-tablet-10in-landscape": (1280, 800, 2),   # 2560x1600
    "ios-iphone-6.9in":     (440, 956, 3),    # 1320x2868
    "ios-iphone-6.5in":     (428, 926, 3),    # 1284x2778
    "ios-ipad-13in":        (1032, 1376, 2),  # 2064x2752
    "ios-ipad-12.9in":      (1024, 1366, 2),  # 2048x2732
}
SCENES = [("01-home", "/"), ("02-stem-splitter", "/studio"), ("03-voice-cleaner", "/studio?tool=clean"),
          ("04-mix-master", "/studio?tool=master"), ("05-converter", "/studio?tool=convert"), ("06-support", "/support")]
for folder, (w, h, sc) in DEVICES.items():
    os.makedirs(os.path.join(OUT, folder), exist_ok=True)
    for name, path in SCENES:
        html = f'<html><body style="margin:0;background:#0B0A14"><iframe src="{BASE}{path}" style="border:0;width:{w}px;height:{h}px;display:block"></iframe></body></html>'
        with tempfile.TemporaryDirectory() as td:
            f = os.path.join(td, "w.html"); open(f, "w").write(html); png = os.path.join(td, "o.png")
            subprocess.run([CH, "--headless=new", "--disable-gpu", "--hide-scrollbars", f"--window-size={w+40},{h+160}", f"--force-device-scale-factor={sc}",
                            "--virtual-time-budget=9000", f"--screenshot={png}", "file://" + f], capture_output=True)
            Image.open(png).convert("RGB").crop((0, 0, w * sc, h * sc)).save(os.path.join(OUT, folder, name + ".png"))
    print(folder, w * sc, "x", h * sc)
