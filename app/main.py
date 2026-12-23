from __future__ import annotations

import logging
import os

from waitress import serve

from .db import DB
from .printer import Printer
from .tracker import Tracker
from .web import create_app


def parts(data_dir: str):
    """Base, suivi et imprimante, prêts à servir."""
    os.makedirs(data_dir, exist_ok=True)
    db = DB(os.path.join(data_dir, "filaments.db"))
    tracker = Tracker(db, data_dir)
    if os.environ.get("SHARE_DIR"):
        tracker.archive.adopt(os.environ["SHARE_DIR"])
    printer = Printer(db, tracker)
    printer.configure()
    return db, tracker, printer


def build():
    app = create_app(*parts(os.environ.get("DATA_DIR", "./data")), share=os.environ.get("SHARE_DIR", ""))
    if os.environ.get("SHARE_DIR"):
        app.extensions["sauvegarde"].start()
    return app


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s : %(message)s")
    serve(build(), host="0.0.0.0", port=int(os.environ.get("PORT", 8080)), threads=8)
