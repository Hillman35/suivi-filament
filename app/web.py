from __future__ import annotations

import base64
import binascii
import csv
import datetime
import hmac
import io
import os
import re
import sqlite3
import zipfile

from flask import Flask, Response, abort, jsonify, redirect, request, send_file, send_from_directory

from . import backup, discovery, models, stats, threemf
from .archive import CHOICES, folders
from .barcodes import Barcodes
from .camera import Camera
from .care import Care, past_day
from .catalog import Catalog
from .control import LOCKED, Control, Locked
from .db import now
from .costs import Costs, shop_price
from .dsm import Sessions
from .handoff import PORT, Handoff, lan_address
from .intake import FIELDS, Intake, open_table, template
from .needs import Needs
from .parts import AMS, SOONEST, Parts
from .printer import explain
from .products import Products, default_core, identity
from .safety import Safety
from .shop import FRESH, Shop, image_type
from .shopping import Shopping
from .threemf import picture
from .system import MACHINE, PERSONAL, WINDOWS
from .tracker import AMS_SLOTS, EXTERNALS
from .update import Updates, installed
from .update_windows import WindowsUpdates

PRINT_FIELDS = "id, name, started_at, ended_at, status, progress, has_data, note, has_cover, file_key != '' AS has_file, file_size, file_model, project_id, project_set"

TYPE_3MF = "application/vnd.ms-package.3dmanufacturing-3dmodel+xml"


def bad(message):
    abort(Response(message, 400, mimetype="text/plain; charset=utf-8"))


def number(value, label, low=0.0, high=100000.0, optional=False):
    if value in (None, "") and optional:
        return None
    try:
        value = float(str(value).replace(",", "."))
    except ValueError:
        bad(f"{label} : nombre attendu.")
    if not low <= value <= high:
        bad(f"{label} : valeur hors limites.")
    return value


def spool_fields(body, partial=False) -> dict:
    out = {}
    for key in ("brand", "material", "variant", "color_name", "location"):
        if key in body:
            out[key] = str(body[key] or "").strip()[:80]
    if (not partial or "material" in out) and not out.get("material"):
        bad("Indiquez la matière.")
    if "color_hex" in body:
        color = str(body["color_hex"]).lstrip("#").upper()
        if not re.fullmatch(r"[0-9A-F]{6}", color):
            bad("Couleur invalide.")
        out["color_hex"] = color
    if "initial_g" in body or not partial:
        out["initial_g"] = number(body.get("initial_g"), "Poids de départ", 1)
    if "core_g" in body:
        out["core_g"] = number(body["core_g"], "Poids de la bobine vide")
    if "price" in body:
        out["price"] = number(body["price"], "Prix", optional=True)
    if "tag" in body:
        out["tag"] = str(body["tag"] or "")[:64] or None
    if "format" in body:
        out["format"] = str(body["format"] or "")
        if out["format"] not in ("", "spool", "refill"):
            bad("Format invalide.")
    if "dried" in body:
        try:
            out["dried_at"] = past_day(str(body["dried"])) if body["dried"] else None
        except ValueError as e:
            bad(str(e))
    if "archived" in body:
        out["archived"] = int(bool(body["archived"]))
    return out


def create_app(db, tracker, printer, share: str = "") -> Flask:
    app = Flask(__name__, static_folder="static", static_url_path="/static")
    app.config["MAX_CONTENT_LENGTH"] = 20 * 1024 * 1024
    password = os.environ.get("APP_PASSWORD", "")

    @app.before_request
    def guard():
        # Sur un PC ou un Mac, l'application n'a pas de mot de passe et ne sert que lui. Un site malveillant pourrait
        # faire pointer son propre nom vers 127.0.0.1 : on n'accepte que les noms de la machine elle-même.
        if PERSONAL and request.host.rsplit(":", 1)[0] not in ("127.0.0.1", "localhost"):
            return Response("Adresse refusée.", 403)
        if request.path in ("/healthz", "/paquets") or (request.method == "GET" and request.path.startswith("/envoi/")):
            return None
        if password:
            given = (request.authorization.password if request.authorization else "") or ""
            if not hmac.compare_digest(given.encode(), password.encode()):
                return Response("Mot de passe requis.", 401, {"WWW-Authenticate": 'Basic realm="Filaments"'})
        # Un autre site ouvert dans le navigateur ne peut pas envoyer ce type de contenu ici.
        if request.method != "GET" and not request.is_json:
            return Response("JSON attendu.", 415)
        return None

    @app.after_request
    def headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Content-Security-Policy"] = "default-src 'self'; img-src 'self' blob:; connect-src 'self' blob:; style-src 'self' 'unsafe-inline'; frame-ancestors 'self'"
        response.headers.setdefault("Cache-Control", "no-cache")
        return response

    def body() -> dict:
        data = request.get_json()
        return data if isinstance(data, dict) else bad("Requête invalide.")

    def download_name(asked, default):
        return re.sub(r'[\x00-\x1f/\\:*?"<>|]+', " ", asked or "").strip()[:150] or default

    def need(table, row_id):
        return db.one(f"SELECT * FROM {table} WHERE id = ?", (row_id,)) or abort(404)

    def spool_ref(value):
        if value in (None, ""):
            return None
        try:
            return need("spools", int(value))["id"]
        except (TypeError, ValueError):
            return bad("Bobine invalide.")

    def with_usages(prints):
        for p in prints:
            p["usages"] = db.all("SELECT * FROM usages WHERE print_id = ? ORDER BY filament_no, id", (p["id"],))
        return prints

    @app.get("/healthz")
    def health():
        return "ok"

    sessions = Sessions()
    control = Control(db, tracker, printer)
    camera = Camera(db, printer.model)
    care = Care(db)
    costs = Costs(db, printer.model)

    def alerts():
        """Alertes du moment. Imprimante éteinte ou injoignable : on ne sait plus."""
        return tracker.alerts.active() if printer.status == "online" else []

    def maintenance():
        return care.view(printer.model(), alerts())

    @app.post("/dsm-check")
    def dsm_check():
        """Appelé par la passerelle dsm_cgi.py, sur le même NAS."""
        if request.remote_addr != "127.0.0.1":
            abort(404)
        data = body()
        user, reason = sessions.check(str(data.get("cookie", "")), str(data.get("token", "")), str(data.get("ip", "")),
                                       int(number(data.get("port") or 0, "Port", high=65535)))
        return jsonify(user=user, reason=reason)

    @app.get("/")
    def index():
        return app.send_static_file("index.html")

    @app.get("/b/<int:code>")
    def label(code):
        """Adresse des étiquettes à QR code : la page ouvre la fiche de la bobine (static/labels.js)."""
        return redirect(f"/?b={code}")

    @app.get("/covers/<int:print_id>.png")
    def cover(print_id):
        return send_from_directory(tracker.covers, f"{print_id}.png", max_age=86400)

    updates = (WindowsUpdates if WINDOWS else Updates)(os.path.dirname(tracker.covers))

    @app.get("/api/state")
    def state():
        s = db.settings()
        version = updates.waiting()
        actions = [{"pane": pane, "text": text} for pane, text in (
            ("printer", printer.action()), ("update", version and f"La version {version} de l'application est disponible.")) if text]
        month = db.one("""SELECT COALESCE(SUM(u.used_g), 0) grams,
              COALESCE(SUM(u.used_g * sp.price / sp.initial_g), 0) cost
            FROM usages u JOIN prints p ON p.id = u.print_id LEFT JOIN spools sp ON sp.id = u.spool_id
            WHERE p.ended_at >= CAST(strftime('%s', 'now', 'localtime', 'start of month', 'utc') AS INTEGER)""")
        todo = db.one("""SELECT COUNT(*) n FROM prints p WHERE p.ended_at IS NOT NULL AND (
              (p.has_data = 0 AND p.progress > 0 AND NOT EXISTS (SELECT 1 FROM usages u WHERE u.print_id = p.id))
              OR EXISTS (SELECT 1 FROM usages u WHERE u.print_id = p.id AND u.spool_id IS NULL AND u.used_g > 0))
              AND p.ended_at > ?""", (int(s["todo_from"]),))["n"]
        spools = db.spools()
        active = with_usages(db.all(f"SELECT {PRINT_FIELDS} FROM prints WHERE ended_at IS NULL ORDER BY id DESC LIMIT 1"))
        costs.attach(active, tracker.view()["remaining_min"])
        return jsonify(
            machine=MACHINE, version=installed(), printer={"model": printer.model(), **models.profile(printer.model()), "status": printer.status, "detail": printer.detail, "files_ok": printer.files_ok, "read_at": printer.last_message, **tracker.view()},
            control=control.view(), light=control.light(), camera=camera.supported(), alerts=alerts(), care=sum(t["due"] for t in maintenance()["tasks"]),
            spools=[{**s, "color_code": catalog.code(s)} for s in spools], shopping=shopping.view(spools), active=active[0] if active else None, month=month, todo=todo,
            low_g=float(s["low_g"]), dry_days=int(s["dry_days"]), actions=actions, keep_files=s["files_gb"] != "0", scanner=s["scanner"] == "1")

    # ---------------------------------------------------------------- alertes et entretien (alerts.py, care.py)

    @app.get("/api/alerts")
    def alerts_get():
        return jsonify(tracker.alerts.page(max(request.args.get("offset", 0, int), 0)))

    @app.get("/api/care")
    def care_get():
        return jsonify(maintenance())

    @app.post("/api/care/<task>")
    def care_done(task):
        try:
            return jsonify(id=care.done(printer.model(), task, str(body().get("date") or ""))), 201
        except KeyError:
            abort(404)
        except ValueError as error:
            return bad(str(error))

    @app.put("/api/care/<task>")
    def care_limit(task):
        hours = body().get("hours")
        try:
            care.limit(printer.model(), task, number(hours, "Heures", low=1, high=10000) if hours not in (None, "") else None)
        except KeyError:
            abort(404)
        return jsonify(ok=True)

    @app.delete("/api/care/<int:row_id>")
    def care_delete(row_id):
        if not need("care", row_id)["task"]:
            abort(404)
        db.run("DELETE FROM care WHERE id = ?", (row_id,))
        return jsonify(ok=True)

    # ---------------------------------------------------------------- autres marques (products.py)

    products = Products(db)

    def in_products(work):
        try:
            return work()
        except ValueError as error:
            return bad(str(error))

    @app.get("/api/products")
    def products_get():
        return jsonify(products.view())

    @app.post("/api/products")
    def product_add():
        return jsonify(id=in_products(lambda: products.add(spool_fields(body())))), 201

    @app.patch("/api/products/<int:product_id>")
    def product_edit(product_id):
        return jsonify(spools=in_products(lambda: products.edit(need("products", product_id), spool_fields(body(), partial=True))))

    @app.delete("/api/products/<int:product_id>")
    def product_delete(product_id):
        need("products", product_id)
        db.run("DELETE FROM products WHERE id = ?", (product_id,))
        return jsonify(ok=True)

    @app.post("/api/products/<int:product_id>/stock")
    def product_stock(product_id):
        return jsonify(db.spool(products.stock(need("products", product_id)))), 201

    # ---------------------------------------------------------------- liste de courses (shopping.py)

    @app.post("/api/minimums")
    def minimum_set():
        data = body()
        try:
            shopping.set(spool_fields({**data, "initial_g": 1000}), int(number(data.get("minimum"), "Minimum", high=1000)))
        except ValueError as error:
            return bad(str(error))
        return jsonify(ok=True)

    # ---------------------------------------------------------------- bobines

    @app.post("/api/spools")
    def spool_add():
        data = body()
        f = spool_fields(data)
        f.setdefault("core_g", default_core(f))
        remaining = number(data.get("remaining_g"), "Poids restant", optional=True)
        if f.get("tag") and db.one("SELECT 1 FROM spools WHERE tag = ?", (f["tag"],)):
            bad("Cette bobine Bambu est déjà enregistrée.")
        many = int(number(data.get("count") or 1, "Nombre de bobines", low=1, high=50))
        if many > 1:
            if f.get("tag") or remaining not in (None, f["initial_g"]):
                bad("Pour ajouter plusieurs bobines à la fois, elles doivent être neuves et sans puce déjà lue.")
            if f.get("price"):          # le prix donné est celui du lot
                f["price"] = round(f["price"] / many, 2)
        with db:
            f["created_at"] = now()
            spool_id, *_ = [db.run(f"INSERT INTO spools ({', '.join(f)}) VALUES ({', '.join('?' * len(f))})",
                                   tuple(f.values())).lastrowid for _ in range(many)]
            if remaining is not None and remaining != f["initial_g"]:
                db.run("INSERT INTO adjustments (spool_id, delta_g, created_at) VALUES (?, ?, ?)",
                       (spool_id, remaining - f["initial_g"], now()))
            if data.get("slot") is not None:
                db.assign_slot(slot_no(data["slot"]), spool_id)
            if data.get("barcode"):
                barcodes.learn(data["barcode"], db.spool(spool_id))
            products.learn(db.spool(spool_id))
        return jsonify(db.spool(spool_id)), 201

    # ---------------------------------------------------------------- tableau Excel ou CSV (intake.py)

    @app.get("/api/intake/modele.xlsx")
    def intake_template():
        return Response(template(), mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": "attachment; filename=MakerDesk-bobines.xlsx"})

    @app.post("/api/intake/read")
    def intake_read():
        data = body()
        try:
            raw = base64.b64decode(str(data.get("data") or ""), validate=True)
        except (binascii.Error, ValueError):
            bad("Fichier mal reçu. Recommencez.")
        try:
            return jsonify(**open_table(str(data.get("name") or ""), raw), fields=[[k, v[0]] for k, v in FIELDS.items()])
        except ValueError as e:
            bad(str(e))

    def intake_rows(data):
        heads, rows = data.get("heads"), data.get("rows")
        if not isinstance(heads, dict) or not isinstance(rows, list) or len(rows) > 3000 or not all(isinstance(r, dict) and isinstance(r.get("cells"), dict) for r in rows):
            bad("Requête invalide.")
        return {str(k): str(v) for k, v in heads.items()}, rows, data.get("gross") is True

    @app.post("/api/intake/check")
    def intake_check():
        return jsonify(rows=intake.check(*intake_rows(body())))

    @app.post("/api/intake/save")
    def intake_save():
        try:
            return jsonify(count=intake.save(*intake_rows(body()))), 201
        except ValueError as e:
            bad(str(e))

    @app.patch("/api/spools/<int:spool_id>")
    def spool_edit(spool_id):
        before = need("spools", spool_id)
        f = spool_fields(body(), partial=True)
        with db:
            if f:
                db.run(f"UPDATE spools SET {', '.join(k + ' = ?' for k in f)} WHERE id = ?", (*f.values(), spool_id))
                if identity(before) != identity({**before, **f}):      # une référence supprimée ne revient pas toute seule
                    products.learn(db.spool(spool_id))
            if f.get("archived"):
                db.run("DELETE FROM slots WHERE spool_id = ?", (spool_id,))
        return jsonify(db.spool(spool_id))

    @app.delete("/api/spools/<int:spool_id>")
    def spool_delete(spool_id):
        need("spools", spool_id)
        if db.spool(spool_id)["usage_count"]:
            bad("Cette bobine figure dans l'historique. Archivez-la plutôt.")
        db.run("DELETE FROM spools WHERE id = ?", (spool_id,))
        return jsonify(ok=True)

    @app.post("/api/spools/<int:spool_id>/adjust")
    def spool_adjust(spool_id):
        need("spools", spool_id)
        target = number(body().get("remaining_g"), "Poids restant")
        with db:
            delta = target - db.spool(spool_id)["remaining_g"]
            db.run("INSERT INTO adjustments (spool_id, delta_g, created_at) VALUES (?, ?, ?)", (spool_id, delta, now()))
        return jsonify(db.spool(spool_id))

    def slot_no(value) -> int:
        if value not in range(AMS_SLOTS) and value not in EXTERNALS:
            bad("Emplacement invalide.")
        return value

    @app.put("/api/slots/<int:slot>")
    def slot_set(slot):
        db.assign_slot(slot_no(slot), spool_ref(body().get("spool_id")))
        return jsonify(ok=True)

    # ---------------------------------------------------------------- impressions

    @app.get("/api/prints")
    def prints():
        offset = max(request.args.get("offset", 0, int), 0)
        rows = db.all(f"SELECT {PRINT_FIELDS} FROM prints WHERE ended_at IS NOT NULL "
                      "ORDER BY started_at DESC, id DESC LIMIT 51 OFFSET ?", (offset,))
        return jsonify(prints=tracker.archive.attach(costs.attach(with_usages(rows[:50]))), more=len(rows) > 50)

    @app.get("/api/stats")
    def statistics():
        span = min(max(request.args.get("months", 12, int), 0), 120)
        first = db.one("SELECT MIN(ended_at) at FROM prints")["at"] or now()      # pas de mois vides avant la toute première
        start = max(first, stats.since(span, now()) if span else 0)
        rows = db.all(f"SELECT {PRINT_FIELDS} FROM prints WHERE ended_at >= ? ORDER BY id", (start,))
        return jsonify(stats.view(costs.attach(with_usages(rows)), {s["id"]: s for s in db.spools()}, now(), start))

    @app.post("/api/prints")
    def print_add():
        data = body()
        used, spool = number(data.get("used_g"), "Poids utilisé"), spool_ref(data.get("spool_id"))
        if spool is None:
            bad("Choisissez une bobine.")
        with db:
            pid = db.run("INSERT INTO prints (name, started_at, ended_at, status, progress) VALUES (?, ?, ?, 'manual', 100)",
                         (str(data.get("name") or "").strip()[:200] or "Ajout manuel", now(), now())).lastrowid
            db.run("INSERT INTO usages (print_id, used_g, spool_id, edited) VALUES (?, ?, ?, 1)", (pid, used, spool))
        return jsonify(id=pid), 201

    @app.delete("/api/prints/<int:print_id>")
    def print_delete(print_id):
        if need("prints", print_id)["ended_at"] is None:
            bad("Cette impression est en cours.")
        db.run("DELETE FROM prints WHERE id = ?", (print_id,))
        path = os.path.join(tracker.covers, f"{print_id}.png")
        if os.path.exists(path):
            os.unlink(path)
        tracker.archive.tidy()
        return jsonify(ok=True)

    @app.get("/api/prints/<int:print_id>/file")
    def print_file(print_id):
        row = need("prints", print_id)
        if request.args.get("kind") == "original":
            project = tracker.archive.attach([row])[0]["project"]
            row = need("projects", project["id"]) if project else {"file_key": ""}
        path = tracker.archive.path(row["file_key"])
        if not path:
            bad(f"La copie de ce fichier n'est pas accessible sur le {MACHINE}. Vérifiez son dossier dans les réglages.")
        return send_file(path, mimetype=TYPE_3MF, as_attachment=True, download_name=download_name(request.args.get("name"), "impression.3mf"), max_age=0)

    @app.post("/api/prints/<int:print_id>/sliced")
    def print_sliced(print_id):
        """Fichier découpé joint par la personne, quand l'imprimante ne le donne pas."""
        row = need("prints", print_id)
        if row["has_data"]:
            bad("Le poids de cette impression est déjà connu.")
        path = handoff.source(str(body().get("token") or "")) or bad("L'envoi du fichier a été interrompu. Recommencez.")
        try:
            data = threemf.parse(path, row["plate"])
        except (ValueError, zipfile.BadZipFile, SyntaxError, KeyError):        # ParseError est une SyntaxError
            bad("Ce fichier n'est pas découpé. Dans Bambu Studio, découpez le plateau, puis choisissez « Exporter fichier tranché du plateau » (.gcode.3mf).")
        if data["ambiguous"] or (row["plate"] and data["plate"] and row["plate"] != data["plate"]):
            bad("Ce fichier ne contient pas ce plateau, ou en contient plusieurs. Exportez seulement le plateau imprimé.")
        tracker.archive.keep(print_id, path)
        tracker.set_file_data(print_id, data)
        return jsonify(ok=True)

    @app.post("/api/prints/<int:print_id>/usages")
    def usage_add(print_id):
        if need("prints", print_id)["ended_at"] is None:
            bad("Cette impression est en cours.")
        data = body()
        used, spool = number(data.get("used_g"), "Poids utilisé"), spool_ref(data.get("spool_id"))
        with db:
            db.run("INSERT INTO usages (print_id, used_g, spool_id, edited) VALUES (?, ?, ?, 1)", (print_id, used, spool))
            # Le poids vient d'être donné à la main : ne plus y ajouter celui du fichier.
            db.run("UPDATE prints SET has_data = 1, note = '' WHERE id = ?", (print_id,))
        return jsonify(ok=True), 201

    @app.patch("/api/usages/<int:usage_id>")
    def usage_edit(usage_id):
        need("usages", usage_id)
        data = body()
        with db:
            if "spool_id" in data:
                db.run("UPDATE usages SET spool_id = ? WHERE id = ?", (spool_ref(data["spool_id"]), usage_id))
            if "used_g" in data:
                db.run("UPDATE usages SET used_g = ?, edited = 1 WHERE id = ?",
                       (number(data["used_g"], "Poids utilisé"), usage_id))
        return jsonify(ok=True)

    @app.get("/api/projects")
    def projects():
        return jsonify(db.all("SELECT id, name, file_size, created_at FROM projects ORDER BY used_at DESC, id DESC LIMIT 200"))

    @app.put("/api/prints/<int:print_id>/project")
    def print_project(print_id):
        need("prints", print_id)
        chosen = body().get("project_id")
        if chosen is not None:
            chosen = need("projects", int(number(chosen, "Fichier", high=1e12)))["id"]
        db.run("UPDATE prints SET project_id = ?, project_set = 1 WHERE id = ?", (chosen, print_id))
        return jsonify(ok=True)

    # ---------------------------------------------------------------- catalogue Bambu Lab

    catalog = Catalog(os.path.dirname(tracker.covers))
    shopping = Shopping(db, catalog)
    intake = Intake(db, catalog, products)

    barcodes = Barcodes(db, catalog)

    @app.post("/api/barcode")
    def barcode_find():
        found = barcodes.find(body().get("barcode"))
        return jsonify(found) if found["barcode"] else bad("Ce code-barres est illisible. Réessayez.")

    @app.get("/api/catalog")
    def catalog_get():
        return jsonify(catalog.get())

    @app.post("/api/catalog/refresh")
    def catalog_refresh():
        try:
            return jsonify(catalog.refresh())
        except Exception as error:
            app.logger.warning("Catalogue : %s", error)
            return bad(f"Le {MACHINE} n'a pas pu joindre le catalogue Bambu Lab. La copie enregistrée reste utilisable.")

    shop = Shop(os.path.dirname(tracker.covers))

    @app.get("/api/photos")
    def photos_get():
        wanted = set(request.args.get("codes", "").split(",")[:60])
        found = shop.photos([i for i in catalog.current["items"] if i["code"] in wanted])
        numbers = [w[5:] for w in wanted if re.fullmatch(r"piece\d{1,24}", w)]
        if numbers:
            found.update(shop.pictures({f"piece{n}": link for n, link in spares.images(numbers).items()}))
        return jsonify({code: data and {"type": image_type(data), "data": base64.b64encode(data).decode()}
                        for code, data in found.items()})

    @app.get("/api/shop")
    def shop_get():
        wanted = set(request.args.get("codes", "").split(",")[:60])
        return jsonify(shop.offers([i for i in catalog.current["items"] if i["code"] in wanted],
                                    request.args.get("max_age", FRESH, type=int)))

    spares = Parts(os.path.dirname(tracker.covers))

    def spare_devices():
        """Imprimante enregistrée, ou à défaut le modèle choisi dans l'onglet, et les AMS de la personne."""
        s, own = db.settings(), printer.model()
        model = own or s["parts_model"]
        ams = [a for a in s["parts_ams"].split(",") if a in AMS] if s["parts_ams"] else ["AMS lite"] if model in ("A1", "A1 mini") else []
        return own, model, ams

    @app.get("/api/parts")
    def parts_get():
        own, model, ams = spare_devices()
        return jsonify({**spares.view(model, ams), "own": own, "model": model, "ams_choices": list(AMS), "models": sorted(set(models.CODES.values()))})

    @app.put("/api/parts")
    def parts_set():
        data, new = body(), {}
        if "ams" in data:
            if not isinstance(data["ams"], list) or any(a not in AMS for a in data["ams"]):
                bad("Modèle d'AMS inconnu.")
            new["parts_ams"] = ",".join(data["ams"]) or "none"
        if "model" in data:
            if data["model"] not in set(models.CODES.values()):
                bad("Modèle d'imprimante inconnu.")
            new["parts_model"] = data["model"]
        db.set_settings(new)
        return jsonify(ok=True)

    @app.post("/api/parts/refresh")
    def parts_refresh():
        _, model, ams = spare_devices()
        if not model:
            bad("Choisissez d'abord un modèle d'imprimante.")
        spares.start(model, ams, SOONEST)
        return parts_get()

    def unpriced():
        """Bobines Bambu Lab en stock dont le prix manque."""
        rows = [{**s, "code": catalog.code(s)} for s in db.spools() if s["price"] is None and not s["archived"]]
        return [s for s in rows if s["code"]]

    @app.post("/api/prices")
    def prices_fill():
        """Reprend le prix actuel de la boutique pour ces bobines. Un prix déjà saisi n'est jamais changé."""
        rows = unpriced()
        wanted = {s["code"] for s in rows}
        offers = shop.offers([i for i in catalog.current["items"] if i["code"] in wanted]) if wanted else {}
        done = 0
        for s in rows:
            price = shop_price(offers.get(s["code"], {}).get("offers", []), s)
            if price is not None:
                done += db.run("UPDATE spools SET price = ? WHERE id = ? AND price IS NULL", (price, s["id"])).rowcount
        return jsonify(done=done, left=len(rows) - done)

    # ---------------------------------------------------------------- envoi vers Bambu Studio

    handoff = Handoff(os.path.dirname(tracker.covers))

    @app.post("/api/envoi")
    def handoff_create():
        data = body()
        try:
            return jsonify(id=handoff.create(str(data.get("name") or ""), int(number(data.get("size"), "Taille", high=1e12))))
        except ValueError as error:
            return bad(str(error))

    @app.post("/api/envoi/<token>")
    def handoff_add(token):
        data = body()
        try:
            chunk = base64.b64decode(str(data.get("data") or ""), validate=True)
            done = handoff.add(token, int(number(data.get("at"), "Position", high=1e12)), chunk)
        except binascii.Error:
            bad("L'envoi du fichier a été interrompu. Recommencez.")
        except ValueError as error:
            bad(str(error))
        if done["path"] and data.get("keep"):
            try:
                done.update(tracker.archive.add_import(handoff.source(token), str(data.get("name") or ""), str(data["folder"] or "") if "folder" in data else None))
            except (OSError, ValueError) as error:
                app.logger.warning("Projet non gardé : %s", error)
                done["refused"] = str(error) if isinstance(error, ValueError) else f"Le {MACHINE} n'a pas pu enregistrer ce fichier."
        return jsonify({**done, "host": lan_address(db.settings()["host"]), "port": PORT})

    @app.get("/envoi/<token>/<name>")
    def handoff_file(token, name):
        path = handoff.file(token, name) or abort(404)
        return send_file(path, mimetype=TYPE_3MF, as_attachment=True,
                         download_name=name, max_age=0)

    # ---------------------------------------------------------------- dossier des fichiers 3MF

    @app.post("/api/folders")
    def folders_get():
        try:
            return jsonify({**folders.listing(str(body().get("path") or "")), "account": folders.account()})
        except ValueError as error:
            return bad(str(error))

    @app.put("/api/files-dir")
    def files_dir():
        try:
            tracker.archive.set_folder(str(body().get("path") or ""))
        except PermissionError:
            return jsonify(ok=False, account=folders.account())
        except ValueError as error:
            bad(str(error))
        return jsonify(ok=True)

    @app.get("/api/files")
    def files_get():
        return jsonify(tracker.archive.usage())

    # ---------------------------------------------------------------- rangement par dossier (library.py)

    library, needs = tracker.archive.library, Needs(db)

    def in_library(work):
        try:
            return work()
        except OSError as error:
            app.logger.warning("Rangement impossible : %s", error)
            return bad(f"Le {MACHINE} a refusé cette opération. Vérifiez le dossier des fichiers 3MF dans les réglages.")
        except ValueError as error:
            return bad(str(error))

    @app.get("/api/library")
    def library_get():
        return jsonify(library.view())

    @app.post("/api/library/scan")
    def library_scan():
        return jsonify(in_library(library.scan))

    @app.post("/api/library/folder")
    def library_create():
        return jsonify(name=in_library(lambda: library.create(body().get("name"))))

    @app.patch("/api/library/folder")
    def library_rename():
        return jsonify(name=in_library(lambda: library.rename(body().get("name"), body().get("to"))))

    @app.delete("/api/library/folder")
    def library_remove():
        return jsonify(moved=in_library(lambda: library.remove(body().get("name"))))

    @app.post("/api/library/needs")
    def library_needs():
        """Filaments demandés par un fichier, ou par tous ceux d'un dossier."""
        folder, name = str(body().get("folder") or ""), body().get("name")
        if name:
            in_library(lambda: library.path(folder, name))
        names = [str(name)] if name else [f["name"] for f in library.view()["files"] if f["folder"] == folder]
        return jsonify(needs.many(tracker.archive.place(folder), names) if names else {"files": {}, "more": False})

    @app.post("/api/library/open")
    def library_open():
        name = str(body().get("name") or "")
        path = in_library(lambda: handoff.offer(library.path(body().get("folder"), name), name))
        return jsonify(path=path, host=lan_address(db.settings()["host"]), port=PORT)

    @app.patch("/api/library/file")
    def library_move():
        return jsonify(in_library(lambda: library.move(body().get("folder"), body().get("name"), body().get("to"), body().get("as"))))

    @app.delete("/api/library/file")
    def library_delete():
        in_library(lambda: library.delete(body().get("folder"), body().get("name")))
        return jsonify(ok=True)

    @app.get("/api/library/photos")
    def library_photos():
        return jsonify(count=len(threemf.photos(in_library(lambda: library.path(request.args.get("folder"), request.args.get("name"))))))

    @app.get("/api/library/picture")
    def library_picture():
        path, no = in_library(lambda: library.path(request.args.get("folder"), request.args.get("name"))), request.args.get("photo", -1, int)
        names = threemf.photos(path) if no >= 0 else []
        data = (threemf.photo(path, names[no]) if no < len(names) else None) if no >= 0 else picture(path, "large" in request.args)
        data = data or b""
        kind = image_type(data) or abort(404)
        response = Response(data, mimetype=kind)
        response.headers["Cache-Control"] = "private, max-age=86400"      # l'adresse porte la date du fichier
        return response

    @app.get("/api/library/file")
    def library_file():
        path = in_library(lambda: library.path(request.args.get("folder"), request.args.get("name")))
        return send_file(path, mimetype=TYPE_3MF, as_attachment=True, download_name=download_name(request.args.get("as"), os.path.basename(path)), max_age=0)

    # ---------------------------------------------------------------- mises à jour et sauvegarde

    @app.route("/paquets", methods=["GET", "POST"])
    def packages():
        if PERSONAL:
            abort(404)
        return jsonify(updates.feed())

    @app.get("/api/update")
    def update_get():
        return jsonify(updates.view("force" in request.args))

    @app.get("/api/version")
    def version_get():
        return jsonify(version=installed())

    @app.post("/api/update/install")
    def update_install():
        if not WINDOWS:
            abort(404)
        try:
            return jsonify(version=updates.install())
        except ValueError as error:
            return bad(str(error))

    auto = None
    if WINDOWS or share:
        from .autobackup import AutoBackup
        auto = app.extensions["sauvegarde"] = AutoBackup(db, share)       # lancée par windows/lanceur.py, ou main.py sur le NAS

    @app.put("/api/backup-dir")
    def backup_dir():
        if not auto or share:
            abort(404)
        try:
            auto.set_folder(str(body().get("path") or ""))
        except PermissionError:
            return jsonify(ok=False, account=folders.account())
        except ValueError as error:
            bad(str(error))
        return jsonify(ok=True)

    safety = Safety(db, os.path.dirname(tracker.covers))

    def keep_safe(reason):
        try:
            return safety.write(reason)
        except OSError as error:
            app.logger.warning("Sauvegarde de sécurité impossible : %s", error)
            return bad("La sauvegarde de sécurité n'a pas pu être écrite. Rien n'a été effacé.")

    @app.post("/api/purge")
    def purge():
        data = body()
        if data.get("what") not in backup.PURGES or str(data.get("confirm", "")).strip().upper() != "EFFACER":
            bad("Choisissez ce qu'il faut effacer et écrivez EFFACER pour confirmer.")
        with tracker.lock:
            saved = keep_safe("purge")
            gone = backup.purge(db, data["what"])
            tracker.archive.tidy()
        for print_id in gone:
            try:
                os.unlink(os.path.join(tracker.covers, f"{print_id}.png"))
            except OSError:
                pass
        return jsonify(saved=saved)

    @app.get("/api/backup")
    def backup_get():
        name = request.args.get("name")
        try:
            response = jsonify(safety.read(name) if name else backup.dump(db))
        except (OSError, ValueError):
            abort(404)
        response.headers["Content-Disposition"] = f"attachment; filename={name or f'sauvegarde-filaments-{datetime.date.today()}.json'}"
        return response

    @app.post("/api/restore")
    def backup_restore():
        try:
            with tracker.lock:
                data = body()
                if "safety" in data:
                    data = safety.read(data["safety"])
                elif "copy" in data and auto:
                    data = auto.read(data["copy"])
                if data.get("application") == "suivi-filament":
                    keep_safe("import")
                count = backup.restore(db, data)
                tracker.archive.tidy()
        except (KeyError, TypeError, AttributeError, sqlite3.Error):
            bad("Cette sauvegarde est abîmée. Rien n'a été modifié.")
        except ValueError as error:
            bad(str(error))
        printer.configure()
        return jsonify(spools=count)

    # ---------------------------------------------------------------- réglages

    @app.get("/api/settings")
    def settings_get():
        s = db.settings()
        code = s.pop("access_code")
        s.pop("sd_keep"), s.pop("files_dir"), s.pop("control_key"), s.pop("backup_dir"), s.pop("share_seen"), s.pop("scan_found"), s.pop("care_hours"), s.pop("kwh"), s.pop("watts"), s.pop("parts_ams"), s.pop("parts_model"), s.pop("products_ready", None)
        return jsonify({**s, "label_hint": f"http://{lan_address(s['host']) or '127.0.0.1'}:{PORT}", "model": printer.model(), "costs": {**costs.view(), "unpriced": len(unpriced())}, "has_code": bool(code), "files": tracker.archive.usage(), "files_choices": CHOICES, "backups": auto and auto.view(), "safeties": safety.view(),
                        "counts": {t: db.one(f"SELECT COUNT(*) n FROM {t}")["n"] for t in ("spools", "prints")}})

    @app.put("/api/settings")
    def settings_set():
        data = body()
        old = db.settings()
        new = {}
        if "host" in data:
            new["host"] = str(data["host"]).strip()
            if new["host"] and not re.fullmatch(r"[A-Za-z0-9.\-]{1,253}", new["host"]):
                bad("Adresse IP invalide.")
        if "serial" in data:
            new["serial"] = str(data["serial"]).strip().upper()
            if new["serial"] and not re.fullmatch(r"[A-Z0-9]{8,24}", new["serial"]):
                bad("Numéro de série invalide.")
        if data.get("access_code"):
            new["access_code"] = str(data["access_code"]).strip()
        if "verify_tls" in data:
            new["verify_tls"] = "1" if data["verify_tls"] else "0"
        if "scanner" in data:
            new["scanner"] = "1" if data["scanner"] else "0"
        if "label_base" in data:
            new["label_base"] = str(data["label_base"]).strip().rstrip("/")
            if new["label_base"] and not re.fullmatch(r"https?://[A-Za-z0-9.\-]{1,100}(:\d{1,5})?(/[A-Za-z0-9._\-]{1,40}){0,3}", new["label_base"]):
                bad("Adresse invalide. Exemple : http://192.168.1.20:8484")
        if "awake" in data:
            new["awake"] = "1" if data["awake"] else "0"
        for key, label, high in (("kwh", "Prix du kWh", 5), ("watts", "Puissance", 3000)):
            if key in data:
                value = number(data[key], label, high=high, optional=True)
                new[key] = "" if value is None or (key == "watts" and not value) else value
        if "dry_days" in data:
            new["dry_days"] = int(number(data["dry_days"], "Délai", high=3650))
        if "low_g" in data:
            new["low_g"] = number(data["low_g"], "Seuil d'alerte")
        # Une autre imprimante remplace celle qui a déjà servi, à ne pas confondre avec un numéro mal saisi au départ.
        replaced = (old["serial"] and new.get("serial", old["serial"]) != old["serial"]
                    and (old["seen"] or db.one("SELECT 1 FROM prints WHERE status != 'manual'")))
        if replaced and new["serial"] and "access_code" not in new:
            bad("Saisissez aussi le code d'accès de la nouvelle imprimante.")
        allowed = control.allowed(data.get("token"))
        moved = new.get("host", old["host"]) != old["host"] or (old["verify_tls"] == "1" and new.get("verify_tls") == "0")
        if moved and old["access_code"] and old["seen"] and "access_code" not in new and not allowed:
            bad("Saisissez aussi le code d'accès : il protège l'imprimante contre un changement d'adresse à votre insu.")
        if "mode" in data:
            if data["mode"] not in ("cloud", "lan"):
                bad("Mode invalide.")
            if data["mode"] == "lan" and not allowed:
                abort(Response(LOCKED, 423))
            new["mode"] = data["mode"]
        if "sd_auto" in data:
            with_card(lambda: printer.sd.set_auto(bool(data["sd_auto"])))
        if "files_gb" in data:
            if data["files_gb"] not in CHOICES:
                bad("Limite invalide.")
            new["files_gb"] = data["files_gb"]
        db.set_settings(new)
        if "files_gb" in new:
            tracker.archive.tidy()
        if any(str(new.get(k, old[k])) != old[k] for k in ("host", "serial", "access_code", "verify_tls")):
            if new.get("serial", old["serial"]) != old["serial"]:
                printer.disconnect()
                tracker.replaced() if replaced else tracker.reset()
                db.set_settings({"sd_auto": "0", "sd_keep": "[]", "model": "", "mode": "cloud"})      # une autre imprimante, donc une autre carte
            db.set_settings({"seen": ""})
            printer.configure()
        return jsonify(ok=True)

    def with_card(work):
        try:
            return work()
        except ValueError as error:
            return bad(str(error))
        except Exception as error:
            app.logger.warning("Carte SD : %s", error)
            return bad(explain(error))

    @app.post("/api/refresh")
    def refresh():
        return jsonify(message=with_card(printer.refresh))

    @app.post("/api/control/unlock")
    def control_unlock():
        try:
            return jsonify(token=control.unlock(body().get("code")))
        except ValueError as error:
            return bad(str(error))

    @app.post("/api/control")
    def control_run():
        data = body()
        try:
            return jsonify(control.run(data.get("action"), data.get("slot"), data.get("on"), data.get("token")))
        except Locked as error:
            return Response(str(error), 423)
        except ValueError as error:
            return bad(str(error))

    @app.post("/api/light")
    def light():
        data = body()
        try:
            return jsonify(control.set_light(data.get("on"), data.get("token")))
        except Locked as error:
            return Response(str(error), 423)
        except ValueError as error:
            return bad(str(error))

    @app.post("/api/camera")
    def camera_image():
        """Une image à la fois : une vidéo continue ne passerait pas par DSM, et bloquerait un fil du serveur."""
        data = body()
        if not control.allowed(data.get("token")):
            return Response(LOCKED, 423)
        after = data.get("after")
        try:
            number_, image = camera.frame(after if isinstance(after, int) else 0)
        except ValueError as error:
            return bad(str(error))
        response = jsonify(number=number_, data=base64.b64encode(image).decode())
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/api/sd")
    def sd_get():
        return jsonify(with_card(printer.sd.files))

    @app.post("/api/sd/delete")
    def sd_delete():
        paths = body().get("paths")
        if not isinstance(paths, list) or not paths or not all(isinstance(p, str) for p in paths):
            bad("Choisissez au moins un fichier.")
        return jsonify(with_card(lambda: printer.sd.delete(paths)))

    @app.post("/api/discover")
    def discover():
        return jsonify(printers=discovery.search())

    @app.post("/api/test-files")
    def test_files():
        return jsonify(printer.test_files())

    @app.get("/api/diagnostic")
    def diagnostic():
        """Dernier état reçu, sans identifiants, pour comprendre un problème avec une vraie imprimante."""
        hidden = re.compile(r"(uid|uuid|_id$|^sn$|serial|ip|url|net|name|file)", re.I)

        def clean(value, key=""):
            if isinstance(value, dict):
                return {k: clean(v, k) for k, v in value.items()}
            if isinstance(value, list):
                return [clean(v, key) for v in value]
            return "***" if hidden.search(key) and value not in ("", "0", 0, None) else value

        with tracker.lock:
            data = {"status": printer.status, "detail": printer.detail, "files_ok": printer.files_ok,
                    "etat": clean(tracker.state), "bobines": clean({str(k): v for k, v in tracker.trays.items()})}
        response = jsonify(data)
        response.headers["Content-Disposition"] = "attachment; filename=diagnostic.json"
        return response

    @app.get("/api/export/<kind>.csv")
    def export(kind):
        if kind == "bobines":
            head = ["Marque", "Matière", "Variante", "Couleur", "Code Bambu", "Hex", "Départ (g)", "Restant (g)", "Prix", "Rangement", "Archivée"]
            rows = [[s["brand"], s["material"], s["variant"], s["color_name"], catalog.code(s), "#" + s["color_hex"], s["initial_g"],
                     round(s["remaining_g"], 1), s["price"], s["location"], "oui" if s["archived"] else "non"] for s in db.spools()]
        elif kind == "impressions":
            head = ["Début", "Impression", "État", "Marque", "Matière", "Couleur", "Utilisé (g)", "Filament (€)"]
            rows = [list(r.values()) for r in db.all(
                """SELECT datetime(p.started_at, 'unixepoch', 'localtime') a, p.name b, p.status c, s.brand d,
                   COALESCE(s.material, u.material) e, s.color_name f, u.used_g g,
                   ROUND(u.used_g * s.price / s.initial_g, 2) h
                   FROM prints p LEFT JOIN usages u ON u.print_id = p.id LEFT JOIN spools s ON s.id = u.spool_id
                   WHERE p.ended_at IS NOT NULL ORDER BY p.started_at""")]
        else:
            abort(404)

        def cell(v):
            if isinstance(v, float):
                return str(v).replace(".", ",")
            return "'" + v if isinstance(v, str) and v[:1] in "=+-@" and v else v
        out = io.StringIO()
        csv.writer(out, delimiter=";").writerows([head] + [[cell(v) for v in r] for r in rows])
        return Response("\ufeff" + out.getvalue(), mimetype="text/csv",
                        headers={"Content-Disposition": f"attachment; filename={kind}.csv"})

    return app
