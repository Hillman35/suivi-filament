"""Pièces de rechange et consommables vendus par Bambu Lab pour l'imprimante enregistrée.

La boutique tient une page par série, qui mélange plusieurs modèles : la page « série A1 » contient surtout des pièces
de l'A1 mini. Sur la fiche de chaque article, elle précise l'appareil compatible, variante par variante : seule cette mention
compte ici. Un article sans mention lisible n'est pas montré. Rien n'est acheté : chaque lien ouvre la boutique."""
from __future__ import annotations

import gzip
import json
import logging
import os
import re
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from .shop import MAX_SIZE, STAY, STORE, listed

log = logging.getLogger("parts")

DAILY = 24 * 3600
SOONEST = 600               # secondes entre deux lectures complètes, même sur demande
PER_PAGE, MAX_PAGES = 12, 20
HANDLE = r"[\w%.-]+"

# Fin de l'adresse des pages de la boutique, pour chaque modèle : pièces, consommables, accessoires.
_SERIES = {
    "A1": ("a1-series", "a1-series", "a1-series"), "A1 mini": ("a1-series", "a1-series", "a1-series"), "A2L": ("a2l",) * 3,
    "P1P": ("p1-series",) * 3, "P1S": ("p1-series",) * 3, "P2S": ("p2s",) * 3, "P3C": ("p3c",) * 3,
    "X1": ("x1-series",) * 3, "X1 Carbon": ("x1-series",) * 3, "X1E": ("x1-series",) * 3, "X2D": ("x2d",) * 3,
    "H2S": ("h2-series",) * 3, "H2D": ("h2-series",) * 3, "H2D Pro": ("h2-series",) * 3, "H2C": ("h2-series",) * 3, "H3C": ("h3c",) * 3,
}
AMS = {"AMS lite": "ams-lite", "AMS": "ams", "AMS 2 Pro": "ams-2-pro", "AMS HT": "ams-ht"}

# Mentions de la boutique -> appareils. « X1C » ne vaut pas pour toute la série ; « P2 » et « X2 » n'ont qu'un modèle.
_X1, _P1, _H2 = ("X1", "X1 Carbon", "X1E"), ("P1P", "P1S"), ("H2S", "H2D", "H2D Pro", "H2C")
MENTIONS = {
    "a1 series": ("A1", "A1 mini"), "a1 mini": ("A1 mini",), "a1": ("A1",), "a2l": ("A2L",),
    "p1 series": _P1, "p1": _P1, "p1p": ("P1P",), "p1s": ("P1S",), "p2s": ("P2S",), "p2": ("P2S",), "p3c": ("P3C",),
    "x1 series": _X1, "x1": ("X1", "X1 Carbon"), "x1c": ("X1 Carbon",), "x1e": ("X1E",), "x2d": ("X2D",), "x2": ("X2D",),
    "h2 series": _H2, "h2": _H2, "h2s": ("H2S",), "h2d": ("H2D",), "h2d pro": ("H2D Pro",), "h2c": ("H2C",), "h3c": ("H3C",),
    "all series": tuple(_SERIES), "all ams series": tuple(AMS), **{name.lower(): (name,) for name in AMS},
}


def devices(text: str) -> set[str]:
    """Appareils nommés par une mention telle que « X1 Series and P1S » ; vide si elle ne commence pas par un appareil connu."""
    refused = {d for m in re.findall(r"\(not for ([^)]*)\)", text, re.I) for d in devices(m)}
    text = re.sub(r"\([^)]*\)|\bbambu lab\b|\bexclusive\b|\blaser\b|^\s*for\b", " ", text, flags=re.I)
    found = [MENTIONS.get(re.sub(r"\s+", " ", p).strip().lower()) for p in re.split(r"[/&,]|\band\b", text, flags=re.I)]
    return {d for f in found if f for d in f} - refused if found[0] else set()


def split(title: str, name: str) -> tuple[str, str]:
    """« PTFE Tubes - A1 / 730mm*2 + 830mm*2 » -> (« A1 », « 730mm*2 + 830mm*2 ») ; mention vide si la boutique n'en donne pas."""
    pieces = (name[len(title):] if name.startswith(title) else name).strip(" -").split(" / ")
    start = next((i for i, p in enumerate(pieces) if devices(p)), None)
    if start is None:           # la mention n'est parfois que dans le titre : « Filament Sensor Base - A1 Series »
        _, dash, last = title.rpartition(" - ")
        return (last if dash and devices(last) else ""), " / ".join(p for p in pieces if p != "Default Title")
    end = start + 1
    while end < len(pieces) and devices(pieces[end]):
        end += 1
    return " / ".join(pieces[start:end]), " / ".join(pieces[:start] + pieces[end:])


def short(title: str) -> str:
    """Titre sans la mention finale : « Extruder Unit - A1 Series » -> « Extruder Unit »."""
    head, dash, last = title.rpartition("-")
    return head.strip(" -") if dash and devices(last) else title


with open(os.path.join(os.path.dirname(__file__), "pieces.json"), encoding="utf-8") as _src:
    _WORDS = json.load(_src)
NAMES, DETAILS = _WORDS["names"], [(re.compile(rf"(?<!\w){k}(?!\w)", re.I), v) for k, v in _WORDS["details"]]


def french(detail: str) -> str:
    for pattern, text in DETAILS:
        detail = pattern.sub(text, detail)
    return detail


class Parts:
    def __init__(self, data_dir: str, store: str = STORE):
        self.store, self.path = store, os.path.join(data_dir, "pieces.json")
        self.lock = threading.Lock()
        self.work: dict | None = None           # lecture en cours : {"done", "total"}
        self.tried: dict[str, float] = {}       # page de série -> dernier essai
        self.failed = False
        try:
            with open(self.path, encoding="utf-8") as src:
                saved = json.load(src)
            self.lists, self.goods = dict(saved["lists"]), dict(saved["goods"])
        except (OSError, ValueError, KeyError, TypeError):
            self.lists, self.goods = {}, {}     # page de série -> {at, items} ; article -> {at, title, offers}

    # ---------------------------------------------------------------- lecture de la boutique

    def _get(self, path: str) -> str:
        request = urllib.request.Request(self.store + path, headers={
            "User-Agent": "suivi-filament", "Accept": "text/html", "Accept-Language": "en", "Accept-Encoding": "gzip"})
        with urllib.request.urlopen(request, timeout=20) as reply:
            data = reply.read(MAX_SIZE)
            if reply.headers.get("Content-Encoding") == "gzip":
                data = gzip.decompress(data)
        return data.decode("utf-8", "replace")

    def _list(self, name: str) -> bool:
        found: list[str] = []
        try:
            for page in range(1, MAX_PAGES + 1):
                html = self._get(f"/collections/{name}?" + (f"page={page}&" if page > 1 else "") + STAY)
                seen = list(dict.fromkeys(re.findall(rf'<h3[^>]*><a[^>]*href="/(?:\w\w/)?products/({HANDLE})["?]', html)))
                found += [h for h in seen if h not in found]
                if len(seen) < PER_PAGE:
                    break
        except Exception as error:
            log.warning("Boutique Bambu Lab, liste %s : %s", name, error)
            return False
        if not found:
            log.warning("Boutique Bambu Lab, liste %s : aucun article lu", name)
            return False
        with self.lock:
            self.lists[name] = {"at": int(time.time()), "items": found}
        return True

    def _good(self, handle: str) -> bool:
        try:
            title, offers = listed(self._get(f"/products/{handle}?{STAY}"))
            if not offers:
                raise ValueError("fiche illisible")
        except Exception as error:
            log.warning("Boutique Bambu Lab, article %s : %s", handle, error)
            return False
        finally:
            with self.lock:
                self.work["done"] += 1
        with self.lock:
            self.goods[handle] = {"at": int(time.time()), "title": title, "offers": offers}
        return True

    def _read(self, names: list[str], max_age: float):
        try:
            old = time.time() - max_age
            with ThreadPoolExecutor(4) as pool:
                fine = all(list(pool.map(self._list, names)))
                handles = list(dict.fromkeys(h for n in names for h in self.lists.get(n, {}).get("items", [])))
                handles = [h for h in handles if self.goods.get(h, {}).get("at", 0) < old]
                with self.lock:
                    self.work["total"] = len(handles)
                self.failed = not (all(list(pool.map(self._good, handles))) and fine)
            with self.lock:
                kept = {h for v in self.lists.values() for h in v["items"]}
                self.goods = {h: g for h, g in self.goods.items() if h in kept}
                text = json.dumps({"lists": self.lists, "goods": self.goods}, ensure_ascii=False)
            temp = self.path + ".tmp"
            with open(temp, "w", encoding="utf-8") as out:
                out.write(text)
            os.replace(temp, self.path)
        except Exception:
            log.exception("Lecture des pièces")
            self.failed = True
        finally:
            with self.lock:
                self.work = None

    def start(self, model: str, ams: list[str], max_age: float = DAILY) -> None:
        """Lit en arrière-plan ce qui manque ou a vieilli. Une seule lecture à la fois."""
        now = time.time()
        with self.lock:
            known = {n: self.lists.get(n, {"at": 0, "items": []}) for n in self._lists_of(model, ams)}
            due = [n for n, v in known.items() if now - self.tried.get(n, 0) > SOONEST
                   and (now - v["at"] > max_age or any(h not in self.goods for h in v["items"]))]
            if self.work or not due:
                return
            self.work = {"done": 0, "total": 0}
            self.tried.update({n: now for n in due})
        threading.Thread(target=self._read, args=(due, max_age), daemon=True).start()

    # ---------------------------------------------------------------- liste pour un appareil

    @staticmethod
    def _lists_of(model: str, ams: list[str]) -> dict[str, str]:
        """Pages de la boutique à lire -> groupe d'articles."""
        spare, used, extra = _SERIES[model]
        return {f"spare-parts-consumables-{used}": "use", "spare-parts-consumables-ams-series": "use",
                f"accessories-for-{extra}": "extra", f"spare-parts-for-{spare}": "spare",
                **{f"spare-parts-for-{AMS[a]}": "ams" for a in ams}}

    def view(self, model: str, ams: list[str]) -> dict:
        ams = [a for a in AMS if a in ams]
        if model not in _SERIES:
            return {"known": False, "items": [], "ams": ams, "loading": None}
        self.start(model, ams)
        wanted, items = {model, *ams}, {}
        with self.lock:
            lists = {n: self.lists.get(n) for n in self._lists_of(model, ams)}
            work, goods = self.work and dict(self.work), self.goods
        for name, group in self._lists_of(model, ams).items():
            for handle in (lists[name] or {}).get("items", []):
                good = goods.get(handle)
                if not good or handle in items:
                    continue
                offers = []
                for o in good["offers"]:
                    mention, detail = split(good["title"], o["name"])
                    fits = devices(mention) & wanted
                    if fits:
                        offers.append({**{k: o[k] for k in ("id", "price", "currency", "stock", "back")}, "for": mention, "detail": french(detail),
                                       "printer": model in fits, "url": f"{self.store}/fr/products/{handle}?id={o['id']}&{STAY}"})
                if offers:
                    name_en = short(good["title"])
                    only_ams = not any(o["printer"] for o in offers)
                    items[handle] = {"key": handle, "name": NAMES.get(name_en, name_en), "title": good["title"], "offers": offers,
                                     "group": "ams" if only_ams and group != "use" else "spare" if group == "ams" else group}
        times = [v["at"] for v in lists.values() if v]
        return {"known": True, "ams": ams, "items": list(items.values()), "loading": work, "failed": self.failed and not work,
                "at": min(times) if times else 0, "url": f"{self.store}/fr/collections/spare-parts-for-{_SERIES[model][0]}?{STAY}"}

    def images(self, numbers: list[str]) -> dict[str, str]:
        """Adresse de la photo de chaque variante, d'après les fiches déjà lues."""
        with self.lock:
            return {o["id"]: o["image"] for g in self.goods.values() for o in g["offers"] if o["id"] in numbers and o["image"]}
