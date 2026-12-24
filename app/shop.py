"""Liens d'achat vers la boutique européenne de Bambu Lab.

La boutique n'accepte pas de panier préparé par un lien : chaque lien ouvre la page du filament, sur la bonne
couleur. L'application lit seulement la fiche publique de la gamme (JSON-LD) et n'achète jamais rien."""
from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

log = logging.getLogger("shop")

STORE = "https://eu.store.bambulab.com"
STAY = "skr=yes"       # sans cela, la boutique renvoie vers celle du pays où se trouve le visiteur
FRESH = 6 * 3600
RETRY = 600
SOONEST = 60            # secondes entre deux lectures d'une même page, même sur demande
MAX_SIZE = 8 * 1024 * 1024
MAX_PHOTO = 200 * 1024
IMAGES = r"https://store\.bblcdn\.(eu|com)/"
SMALL = "__op__resize,m_lfit,w_200__op__format,f_auto__op__quality,q_80"     # même forme que sur le site : 200 pixels, 4 ko

# Page de la boutique pour chaque gamme du catalogue. Une gamme absente passe par la recherche.
PAGES = {
    "PLA Basic": "pla-basic-filament", "PLA Matte": "pla-matte", "PLA Glow": "pla-glow", "PLA Marble": "pla-marble",
    "PLA Aero": "pla-aero", "PLA Sparkle": "pla-sparkle", "PLA Metal": "pla-metal", "PLA Translucent": "pla-translucent",
    "PLA Silk+": "pla-silk-upgrade", "PLA Silk": "pla-silk-multi-color", "PLA Galaxy": "pla-galaxy", "PLA Wood": "pla-wood",
    "PLA-CF": "pla-cf", "PLA Tough+": "pla-tough-upgrade", "PETG Basic": "petg-basic", "PETG HF": "petg-hf",
    "PETG Translucent": "petg-translucent", "PETG-CF": "petg-cf", "ABS": "abs-filament", "ABS-GF": "abs-gf",
    "ASA": "asa-filament", "ASA Aero": "asa-aero", "ASA-CF": "asa-cf", "PC": "pc-filament", "PC FR": "pc-fr",
    "TPU for AMS": "tpu-for-ams", "TPU 95A HF": "tpu-95a-hf", "TPU 90A": "tpu-85a-tpu-90a", "TPU 85A": "tpu-85a-tpu-90a",
    "PAHT-CF": "paht-cf", "PA6-GF": "pa6-gf", "PA6-CF": "pa6-cf", "PET-CF": "pet-cf", "PPA-CF": "ppa-cf", "PVA": "pva",
    "PETG Matte": "petg-matte", "PLA Palette": "pla-palette", "PLA Pure": "pla-pure", "PPS-CF": "pps-cf",
    "Support for ABS": "support-for-abs", "Support for PLA": "support-for-pla-new", "Support for PLA/PETG": "support-for-pla-petg",
}
GRADIENT = "pla-basic-gradient"       # couleurs dégradées du PLA Basic, vendues sur une page à part


def page_of(item: dict) -> str:
    return GRADIENT if item["range"] == "PLA Basic" and len(item["colors"]) > 1 else PAGES.get(item["range"], "")


def form(name: str) -> bool | None:
    """Recharge, avec bobine, ou rien : la boutique ne le précise pas pour toutes les gammes (TPU 85A et 90A)."""
    return True if re.search(r"/\s*refill", name, re.I) else False if re.search("with spool", name, re.I) else None


def listed(html: str) -> tuple[str, list[dict]]:
    """Titre et variantes d'une fiche publique de la boutique, avec leur prix et leur disponibilité."""
    title, out = "", []
    # Le retour prévu d'un article en rupture n'est que dans les données internes de la page, coupées en morceaux.
    inner = re.sub(r'"\]\)</script><script>self\.__next_f\.push\(\[1,"', "", html).replace('\\"', '"')
    back = dict(re.findall(r'\{"id":"(\d+)","price":[^{}]*?"isSoldOut":true,"eta":"(\d{13})"', inner))
    for block in re.findall(r"<script[^>]*application/ld\+json[^>]*>(.*?)</script>", html, re.S):
        try:
            data = json.loads(block)
        except ValueError:
            continue
        for group in data if isinstance(data, list) else [data]:
            for v in (group.get("hasVariant") or []) if isinstance(group, dict) else []:
                offer = v.get("offers") or {}
                offer = offer[0] if isinstance(offer, list) and offer else offer
                number = re.search(r"[?&]id=(\d+)", str(offer.get("url")))
                if not number:
                    continue
                title = title or str(group.get("name") or "")
                price = offer.get("price")
                out.append({
                    "id": number[1], "name": str(v.get("name")), "image": str(v.get("image") or ""),
                    "currency": str(offer.get("priceCurrency") or ""),
                    "price": float(price) if re.fullmatch(r"\d+(\.\d+)?", str(price)) else None,
                    "stock": str(offer.get("availability", "")).endswith("InStock"),
                    "back": int(back[number[1]]) // 1000 if number[1] in back else None})
    return title, out


def variants(html: str) -> dict[str, list[dict]]:
    """Offres par code couleur, d'après la fiche publique : « PLA Basic - Orange (10300) / Refill / 1kg »."""
    out: dict[str, list[dict]] = {}
    for offer in listed(html)[1]:
        name = offer.pop("name")
        code = re.search(r"\((\d{5})\)", name)
        if code:
            weight = re.search(r"\d+(\.\d+)?\s*k?g\b", name)
            out.setdefault(code[1], []).append({**offer, "refill": form(name), "weight": weight[0] if weight else ""})
    return out


class Shop:
    def __init__(self, data_dir: str, store: str = STORE):
        self.store = store
        self.photo_dir = os.path.join(data_dir, "vignettes")
        self.reading: dict[str, threading.Lock] = {}
        self.lock = threading.Lock()
        self.pages: dict[str, tuple[float, dict]] = {}      # page -> (heure de lecture, offres)
        self.failed: dict[str, float] = {}

    def _read_url(self, page: str) -> str:
        return f"{self.store}/products/{page}" + (f"?{STAY}" if self.store.startswith("http") else "")

    def _page(self, page: str, max_age: float) -> tuple[float, dict]:
        with self.lock:
            one = self.reading.setdefault(page, threading.Lock())
        with one:                   # les prix et les photos demandent souvent la même page en même temps
            return self._read(page, max_age)

    def _read(self, page: str, max_age: float) -> tuple[float, dict]:
        with self.lock:
            at, offers = self.pages.get(page, (0.0, {}))
        if time.time() - at < max(SOONEST, min(max_age, FRESH if offers else RETRY)):
            return at, offers
        if offers and time.time() - self.failed.get(page, 0) < SOONEST:
            return at, offers
        try:
            request = urllib.request.Request(self._read_url(page), headers={
                "User-Agent": "suivi-filament", "Accept": "text/html", "Accept-Language": "en"})
            with urllib.request.urlopen(request, timeout=12) as reply:
                offers = variants(reply.read(MAX_SIZE).decode("utf-8", "replace"))
        except Exception as error:
            log.warning("Boutique Bambu Lab, page %s : %s", page, error)
            self.failed[page] = time.time()
            if offers:              # garde les prix déjà lus, avec leur heure
                return at, offers
        with self.lock:
            self.pages[page] = (time.time(), offers)
        return time.time(), offers

    def link(self, item: dict, number: str = "") -> str:
        page = page_of(item)
        if not page:
            return f"{self.store}/fr/search?" + urllib.parse.urlencode({"q": item["range"]}) + f"&{STAY}"
        return f"{self.store}/fr/products/{page}" + (f"?id={number}&{STAY}" if number else f"?{STAY}")

    def offers(self, items: list[dict], max_age: float = FRESH) -> dict[str, dict]:
        pages = sorted({p for p in map(page_of, items) if p})
        with ThreadPoolExecutor(4) as pool:
            known = dict(zip(pages, pool.map(lambda p: self._page(p, max_age), pages)))
        out = {}
        for item in items:
            at, page = known.get(page_of(item), (0, {}))
            found = page.get(item["code"], [])
            out[item["code"]] = {"url": self.link(item), "read": bool(page), "at": int(at),      # page lue : une couleur absente n'est pas en vente
                                 "offers": [{**{k: v for k, v in o.items() if k != "image"}, "url": self.link(item, o["id"])} for o in found]}
        return out

    # ---------------------------------------------------------------- photos des couleurs

    def photos(self, items: list[dict]) -> dict[str, bytes | None]:
        """Petite photo de chaque couleur, lue une seule fois sur la boutique puis gardée sur le NAS."""
        os.makedirs(self.photo_dir, exist_ok=True)
        out = {i["code"]: self._saved(i["code"]) for i in items}
        missing = [i for i in items if not out[i["code"]]]
        pages = sorted({p for p in map(page_of, missing) if p})
        with ThreadPoolExecutor(6) as pool:
            known = dict(zip(pages, pool.map(lambda p: self._page(p, FRESH)[1], pages)))
        out.update(self.pictures({i["code"]: next((o["image"] for o in known.get(page_of(i), {}).get(i["code"], []) if o["image"]), "")
                                  for i in missing}))
        return out

    def pictures(self, links: dict[str, str]) -> dict[str, bytes | None]:
        """Petites photos de la boutique : nom de la copie sur le NAS -> adresse."""
        os.makedirs(self.photo_dir, exist_ok=True)
        with ThreadPoolExecutor(6) as pool:
            return dict(zip(links, pool.map(lambda code, link: self._saved(code) or self._download(code, link), links, links.values())))

    def _path(self, code: str) -> str:
        return os.path.join(self.photo_dir, re.sub(r"\W", "", code))

    def _saved(self, code: str) -> bytes | None:
        try:
            with open(self._path(code), "rb") as src:
                return src.read()
        except OSError:
            return None

    def _download(self, code: str, link: str) -> bytes | None:
        if not re.match(IMAGES, link):
            return None
        try:
            request = urllib.request.Request(link + SMALL, headers={
                "User-Agent": "suivi-filament", "Accept": "image/jpeg,image/png"})       # sans Accept, le serveur échoue
            with urllib.request.urlopen(request, timeout=8) as reply:
                data = reply.read(MAX_PHOTO + 1)
            if len(data) > MAX_PHOTO or not image_type(data):
                raise ValueError("image inattendue")
            temp = f"{self._path(code)}.{threading.get_ident()}.tmp"
            with open(temp, "wb") as out:
                out.write(data)
            os.replace(temp, self._path(code))
            return data
        except Exception as error:
            log.warning("Photo de la couleur %s : %s", code, error)
            return None


def image_type(data: bytes) -> str:
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    return "image/webp" if data[:4] == b"RIFF" and data[8:12] == b"WEBP" else ""
