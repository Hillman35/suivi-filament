"""Récupère sur l'imprimante le fichier de l'impression et y lit le poids de chaque filament."""
from __future__ import annotations

import ftplib
import html
import os
import re
import ssl
import tempfile
import zipfile
import zlib
from xml.etree import ElementTree

CERTS = os.path.join(os.path.dirname(__file__), "certs")
DIRS = ("/cache/", "/")
ILLEGAL = '/\\:*?"<>|'
MAX_ENTRY = 20 * 1024 * 1024
MAX_PHOTOS = 20


def tls_context(verify: bool) -> ssl.SSLContext:
    if verify:
        ctx = ssl.create_default_context()
        for name in os.listdir(CERTS):
            if name.endswith(".cert"):
                ctx.load_verify_locations(cafile=os.path.join(CERTS, name))
        # Les certificats Bambu sont émis pour le numéro de série, pas pour l'adresse IP,
        # et leur autorité ne respecte pas le mode strict de Python 3.13.
        ctx.verify_flags &= ~ssl.VERIFY_X509_STRICT
        ctx.check_hostname = False
    else:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    ctx.maximum_version = ssl.TLSVersion.TLSv1_2
    return ctx


class ImplicitFTPS(ftplib.FTP_TLS):
    """FTPS implicite (port 990), avec reprise de la session TLS sur le canal de données."""
    _sock = None

    @property
    def sock(self):
        return self._sock

    @sock.setter
    def sock(self, value):
        if value is not None and not isinstance(value, ssl.SSLSocket):
            value = self.context.wrap_socket(value, server_hostname=self.host)
        self._sock = value

    def ntransfercmd(self, cmd, rest=None):
        conn, size = ftplib.FTP.ntransfercmd(self, cmd, rest)
        # Certaines A1 ne savent pas chiffrer le canal des données : voir Printer.files.
        if self._prot_p:
            conn = self.context.wrap_socket(conn, server_hostname=self.host, session=self.sock.session)
        return conn, size


def connect(host: str, code: str, verify: bool, port: int = 990, private: bool = True) -> ImplicitFTPS:
    ftp = ImplicitFTPS(context=tls_context(verify), timeout=20)
    # Les noms de fichiers hors UTF-8 ne doivent pas interrompre la lecture d'un dossier.
    ftp.encoding = "utf-8"
    ftp.connect(host, port)
    ftp.login("bblp", code)
    if private:
        ftp.prot_p()
    else:
        ftp.voidcmd("PBSZ 0")       # attendu avant tout PROT ; prot_p l'envoie déjà
        ftp.prot_c()
    return ftp


def _keys(name: str) -> set[str]:
    """Formes comparables d'un nom : sans extension, sans séparateurs, avec les caractères
    interdits soit supprimés, soit remplacés par leur code hexadécimal comme le fait l'imprimante."""
    name = re.sub(r"(\.gcode)?\.3mf$", "", html.unescape(name), flags=re.I)
    coded = "".join(f"{ord(c):02x}" if c in ILLEGAL else c for c in name)
    return {k for k in (re.sub(r"[\W_]+", "", n).lower() for n in (name, coded)) if k}


def candidates(subtask: str, gcode_file: str) -> list[str]:
    names = []
    base = os.path.basename(gcode_file or "")
    if base.lower().endswith(".3mf"):
        names.append(base)
    for name in (subtask, html.unescape(subtask or "")):
        if name and not any(c in name for c in "/\\\r\n"):
            names += [name] if name.lower().endswith(".3mf") else [f"{name}.3mf", f"{name}.gcode.3mf"]
    return list(dict.fromkeys(names))


def _listing(ftp, folder) -> list[str]:
    try:
        return [os.path.basename(n) for n in ftp.nlst(folder)]
    except ftplib.error_perm:
        return []


def find(listings: dict, subtask: str, gcode_file: str) -> str | None:
    """Chemin du .3mf d'une impression parmi les noms de chaque dossier."""
    path = next((folder + name for name in candidates(subtask, gcode_file)
                 for folder in DIRS if name in listings[folder]), None)
    if path is None:
        wanted = _keys(subtask or "") or _keys(os.path.basename(gcode_file or ""))
        path = next((folder + name for folder in DIRS for name in listings[folder]
                     if name.lower().endswith(".3mf") and _keys(name) & wanted), None)
    return path


def fetch(ftp, subtask: str, gcode_file: str) -> tuple[str, str] | None:
    """Télécharge le .3mf de l'impression. Renvoie la copie temporaire, à supprimer par l'appelant, et son chemin d'origine."""
    path = find({folder: _listing(ftp, folder) for folder in DIRS}, subtask, gcode_file)
    if path is None:
        return None
    fd, tmp = tempfile.mkstemp(suffix=".3mf")
    try:
        with os.fdopen(fd, "wb") as out:
            ftp.retrbinary(f"RETR {path}", out.write, blocksize=65536)
        return tmp, path
    except BaseException:
        os.unlink(tmp)
        raise


def _read(archive, name) -> bytes | None:
    try:
        info = archive.getinfo(name)
    except KeyError:
        return None
    return archive.read(info) if info.file_size <= MAX_ENTRY else None


def photos(path: str) -> list[str]:
    """Photos en pleine définition que l'auteur a jointes au projet. Rien ne dit laquelle a servi à la miniature."""
    try:
        with zipfile.ZipFile(path) as archive:
            return [n for n in archive.namelist() if re.fullmatch(r"/?auxiliaries/(model|profile) pictures/[^/]+\.(png|jpe?g|webp)", n, re.I)][:MAX_PHOTOS]
    except (OSError, zipfile.BadZipFile):
        return []


def photo(path: str, name: str) -> bytes | None:
    try:
        with zipfile.ZipFile(path) as archive:
            return _read(archive, name)
    except (OSError, zipfile.BadZipFile, zlib.error, RuntimeError, NotImplementedError):
        return None


def picture(path: str, large: bool = False) -> bytes | None:
    """Image d'ensemble du fichier, entière ; à défaut, celle du premier plateau. None s'il n'en contient pas."""
    names = ["auxiliaries/.thumbnails/thumbnail_3mf.png", "auxiliaries/.thumbnails/thumbnail_small.png",
             "auxiliaries/.thumbnails/thumbnail_middle.png", "metadata/thumbnail.png"]
    if large:
        names.insert(0, names.pop(2))       # la même image, en 680 pixels au lieu de 240
    try:
        with zipfile.ZipFile(path) as archive:
            have = {n.lower().lstrip("/"): n for n in archive.namelist()}
            plates = sorted((n for n in have if re.fullmatch(r"metadata/plate_\d+\.png", n)), key=lambda n: int(re.search(r"\d+", n)[0]))
            for name in (*names, *plates[:1]):
                data = _read(archive, have[name]) if name in have else None
                if data and len(data) > 100:         # certains logiciels rangent une image vide
                    return data
    except (OSError, zipfile.BadZipFile, zlib.error, RuntimeError, NotImplementedError):
        pass
    return None


def _meta(plate, key):
    node = plate.find(f"metadata[@key='{key}']")
    return node.get("value") if node is not None else None


def parse(path: str, plate_no: int | None) -> dict:
    """{'plate', 'ambiguous', 'filaments': [{'no','material','color','grams'}], 'cover'}"""
    with zipfile.ZipFile(path) as archive:
        raw = _read(archive, "Metadata/slice_info.config")
        if raw is None:
            raise ValueError("le fichier ne contient pas les poids calculés à la découpe")
        plates = ElementTree.fromstring(raw).findall("plate")
        if not plates:
            raise ValueError("le fichier ne contient aucun plateau découpé")
        plate = next((p for p in plates if plate_no and _meta(p, "index") == str(plate_no)), None)
        ambiguous = plate is None and len(plates) > 1
        plate = plates[0] if plate is None else plate
        index = _meta(plate, "index")
        filaments = [{
            "no": int(f.get("id")),
            "material": f.get("type") or "",
            "color": (f.get("color") or "").lstrip("#")[:6].upper(),
            "grams": float(f.get("used_g") or 0),
        } for f in plate.findall("filament")]
        return {
            "plate": int(index) if index and index.isdigit() else None,
            "ambiguous": ambiguous,
            "filaments": filaments,
            "cover": _read(archive, f"Metadata/plate_{index}.png") if index else None,
        }
