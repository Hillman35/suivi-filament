from __future__ import annotations

import logging
import os

from waitress import serve

from .db import DB
from .printer import Printer
from .tracker import Tracker
from .web import create_app


def build():
    data_dir = os.environ.get("DATA_DIR", "./data")
    os.makedirs(data_dir, exist_ok=True)
    db = DB(os.path.join(data_dir, "filaments.db"))
    tracker = Tracker(db, data_dir)
    printer = Printer(db, tracker)
    printer.configure()
    return create_app(db, tracker, printer)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s : %(message)s")
    serve(build(), host="0.0.0.0", port=int(os.environ.get("PORT", 8080)), threads=8)
