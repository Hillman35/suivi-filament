"""Refait les images de l'icône à partir des deux dessins : python outils/icone/dessiner.py (demande Playwright et Pillow)."""
import os

from PIL import Image
from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
IMAGES = os.path.join(ROOT, "synology", "ui", "images")

with sync_playwright() as p:
    browser = p.chromium.launch(executable_path=os.environ.get("CHROMIUM"))
    for size in (16, 24, 32, 48, 64, 72, 128, 256, 512):
        with open(os.path.join(HERE, "petite.svg") if size <= 24 else os.path.join(ROOT, "app", "static", "icon.svg"), encoding="utf-8") as f:
            svg = f.read()
        page = browser.new_page(viewport={"width": size, "height": size})
        page.set_content(f"<style>*{{margin:0}}svg{{display:block;width:{size}px;height:{size}px}}</style>{svg}")
        page.screenshot(path=os.path.join(HERE if size in (128, 512) else IMAGES, f"makerdesk-{size}.png"), omit_background=True)
    browser.close()

image = lambda size, folder=IMAGES: Image.open(os.path.join(folder, f"makerdesk-{size}.png")).convert("RGBA")      # noqa: E731
image(64).save(os.path.join(ROOT, "synology", "PACKAGE_ICON.PNG"))
image(256).save(os.path.join(ROOT, "synology", "PACKAGE_ICON_256.PNG"))
image(256).save(os.path.join(HERE, "makerdesk.ico"), sizes=[(s, s) for s in (16, 24, 32, 48, 64, 256)], append_images=[image(s) for s in (16, 24, 32, 48, 64)])
