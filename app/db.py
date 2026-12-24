"""Stockage SQLite. Le poids restant n'est jamais stocké : il est calculé à partir
du poids de départ, des corrections manuelles et des consommations."""
from __future__ import annotations

import sqlite3
import threading
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS spools (
  id INTEGER PRIMARY KEY,
  brand TEXT NOT NULL DEFAULT '',
  material TEXT NOT NULL,
  variant TEXT NOT NULL DEFAULT '',
  color_name TEXT NOT NULL DEFAULT '',
  color_hex TEXT NOT NULL DEFAULT '888888',
  initial_g REAL NOT NULL,
  core_g REAL NOT NULL DEFAULT 250,
  price REAL,
  location TEXT NOT NULL DEFAULT '',
  tag TEXT UNIQUE,
  archived INTEGER NOT NULL DEFAULT 0,
  created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS products (   -- catalogue « Autres marques » (products.py)
  id INTEGER PRIMARY KEY,
  brand TEXT NOT NULL,
  material TEXT NOT NULL,
  variant TEXT NOT NULL DEFAULT '',
  color_name TEXT NOT NULL DEFAULT '',
  color_hex TEXT NOT NULL DEFAULT '888888',
  initial_g REAL NOT NULL,
  core_g REAL NOT NULL DEFAULT 250,
  price REAL,
  created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS adjustments (
  id INTEGER PRIMARY KEY,
  spool_id INTEGER NOT NULL REFERENCES spools(id) ON DELETE CASCADE,
  delta_g REAL NOT NULL,
  created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS slots (
  slot INTEGER PRIMARY KEY,
  spool_id INTEGER UNIQUE REFERENCES spools(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS prints (
  id INTEGER PRIMARY KEY,
  job_id TEXT NOT NULL DEFAULT '',
  name TEXT NOT NULL,
  gcode_file TEXT NOT NULL DEFAULT '',
  plate INTEGER,
  started_at INTEGER NOT NULL,
  ended_at INTEGER,
  status TEXT NOT NULL,          -- printing, done, failed, unknown, manual
  progress REAL NOT NULL DEFAULT 0,
  mapping TEXT,                  -- JSON : emplacement par filament du logiciel de découpe
  slots_snapshot TEXT,           -- JSON : bobine par emplacement au départ
  has_data INTEGER NOT NULL DEFAULT 0,
  note TEXT NOT NULL DEFAULT '',
  has_cover INTEGER NOT NULL DEFAULT 0,
  file_path TEXT NOT NULL DEFAULT '',  -- fichier lu sur la carte SD, vide s'il n'y est plus
  file_key TEXT NOT NULL DEFAULT '',   -- copie gardée sur le NAS (archive.py), vide s'il n'y en a pas
  file_size INTEGER NOT NULL DEFAULT 0,
  file_model INTEGER NOT NULL DEFAULT 0,
  project_id INTEGER REFERENCES projects(id) ON DELETE SET NULL,
  project_set INTEGER NOT NULL DEFAULT 0   -- choisi par la personne, même s'il n'y en a aucun
);
CREATE TABLE IF NOT EXISTS files (   -- copies créées par l'application : elle n'efface jamais autre chose
  key TEXT PRIMARY KEY,          -- empreinte du contenu
  folder TEXT NOT NULL,
  name TEXT NOT NULL,
  size INTEGER NOT NULL,
  mtime INTEGER NOT NULL,
  category TEXT NOT NULL DEFAULT '',   -- sous-dossier choisi par la personne (library.py)
  pinned INTEGER NOT NULL DEFAULT 0    -- rangé par la personne : jamais effacé tout seul
);
CREATE TABLE IF NOT EXISTS made_folders (   -- dossiers créés par l'application : la désinstallation ne retire que ceux-là, une fois vides
  path TEXT PRIMARY KEY
);
CREATE TABLE IF NOT EXISTS file_needs (   -- filaments demandés par chaque fichier de l'onglet Fichiers (needs.py) ; se refait tout seul
  path TEXT PRIMARY KEY,
  stamp TEXT NOT NULL,
  plates TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS projects (   -- projets d'origine gardés sur le NAS (archive.py)
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  file_key TEXT NOT NULL,
  file_size INTEGER NOT NULL,
  plates TEXT NOT NULL,          -- JSON : noms donnés aux plateaux
  created_at INTEGER NOT NULL,
  used_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS usages (
  id INTEGER PRIMARY KEY,
  print_id INTEGER NOT NULL REFERENCES prints(id) ON DELETE CASCADE,
  filament_no INTEGER,
  slot INTEGER,
  material TEXT NOT NULL DEFAULT '',
  color_hex TEXT NOT NULL DEFAULT '',
  planned_g REAL,
  used_g REAL NOT NULL DEFAULT 0,
  edited INTEGER NOT NULL DEFAULT 0,
  spool_id INTEGER REFERENCES spools(id) ON DELETE SET NULL
);
CREATE TABLE IF NOT EXISTS barcodes (   -- codes-barres déjà associés à une bobine
  barcode TEXT PRIMARY KEY,
  brand TEXT NOT NULL,
  material TEXT NOT NULL,
  variant TEXT NOT NULL,
  color_name TEXT NOT NULL,
  color_hex TEXT NOT NULL,
  initial_g REAL NOT NULL,
  core_g REAL NOT NULL,
  price REAL
);
CREATE TABLE IF NOT EXISTS minimums (   -- bobines à garder d'avance, par filament (shopping.py)
  id INTEGER PRIMARY KEY,
  brand TEXT NOT NULL,
  material TEXT NOT NULL,
  variant TEXT NOT NULL,
  color_name TEXT NOT NULL,
  color_hex TEXT NOT NULL,
  minimum INTEGER NOT NULL,
  format TEXT NOT NULL DEFAULT ''      -- format à racheter, comme dans spools ; vide si peu importe
);
CREATE TABLE IF NOT EXISTS alerts (   -- journal des messages de l'imprimante (alerts.py)
  id INTEGER PRIMARY KEY,
  code TEXT NOT NULL,            -- 16 chiffres hexadécimaux, ou 8 pour une erreur d'impression
  model TEXT NOT NULL DEFAULT '',
  print_id INTEGER REFERENCES prints(id) ON DELETE SET NULL,
  started_at INTEGER NOT NULL,
  ended_at INTEGER
);
CREATE TABLE IF NOT EXISTS care (     -- entretiens faits (care.py) ; tâche vide : début du carnet de cette imprimante
  id INTEGER PRIMARY KEY,
  serial TEXT NOT NULL,
  task TEXT NOT NULL,
  done_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS wear (     -- heures et bobines des impressions purgées, pour le carnet d'entretien
  id INTEGER PRIMARY KEY,
  at INTEGER NOT NULL,
  hours REAL NOT NULL,
  plain REAL NOT NULL,
  abrasive REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS usages_print ON usages(print_id);
CREATE INDEX IF NOT EXISTS usages_spool ON usages(spool_id);
"""

SPOOL_SELECT = """
SELECT s.*,
  s.initial_g
  + COALESCE((SELECT SUM(delta_g) FROM adjustments a WHERE a.spool_id = s.id), 0)
  - COALESCE((SELECT SUM(u.used_g) FROM usages u JOIN prints p ON p.id = u.print_id
              WHERE u.spool_id = s.id AND p.ended_at IS NOT NULL), 0) AS remaining_g,
  COALESCE((SELECT SUM(u.planned_g) FROM usages u JOIN prints p ON p.id = u.print_id
            WHERE u.spool_id = s.id AND p.ended_at IS NULL), 0) AS reserved_g,
  (SELECT COUNT(*) FROM usages u WHERE u.spool_id = s.id) AS usage_count,
  (SELECT slot FROM slots WHERE spool_id = s.id) AS slot
FROM spools s
"""

DEFAULTS = {
    "host": "", "serial": "", "access_code": "", "verify_tls": "1",
    "low_g": "150",
    "dry_days": "0",   # rappel du séchage, en jours après le dernier noté ; 0 pour jamais
    "scanner": "0",    # un lecteur de code-barres est branché
    "label_base": "",  # adresse mise dans les QR codes des étiquettes ; vide pour celle du NAS sur le réseau local
    "sd_auto": "0",    # supprimer le fichier de la carte SD après une impression réussie
    "sd_keep": "[]",   # fichiers présents à l'activation, à ne jamais supprimer tout seul
    "files_gb": "5",   # place maximale des copies de fichiers 3MF sur le NAS ; 0 pour ne rien garder
    "files_dir": "",   # dossier choisi pour ces copies ; vide pour celui de l'application
    "scan_found": "[]",    # sous-dossiers où le scan a trouvé des fichiers 3MF (library.py)
    "share_seen": "0", # NAS : dossier partagé du paquet déjà utilisé pour ces copies ; « 1 » pour celui de la 1.21
    "model": "",       # modèle indiqué par l'imprimante
    "mode": "cloud",   # « lan » : la personne autorise les commandes
    "control_key": "", # secret des appareils autorisés à commander
    "backup_dir": "",  # Windows : dossier des sauvegardes automatiques ; vide pour celui de départ
    "awake": "1",      # Windows : pas de mise en veille pendant une impression
    "todo_from": "0",  # bobines effacées à cette date : les impressions d'avant ne sont plus « à compléter »
    "kwh": "",         # prix de l'électricité en €/kWh ; vide pour celui de costs.py
    "watts": "",       # puissance moyenne choisie par la personne ; vide pour les mesures de Bambu Lab
    "care_hours": "{}",    # limites en heures choisies par la personne, par tâche d'entretien (care.py)
    "parts_ams": "",   # AMS retenus pour les pièces de rechange, séparés par des virgules ; « none » pour aucun, vide pour celui du modèle
    "parts_model": "", # modèle choisi pour les pièces, tant qu'aucune imprimante n'est enregistrée
    "seen": "",        # l'imprimante a déjà répondu avec ces réglages
}


def now() -> int:
    return int(time.time())


class DB:
    def __init__(self, path: str):
        self.lock = threading.RLock()
        self.conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        before = {r["name"] for r in self.conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        self.conn.executescript(SCHEMA)
        have = {r["name"] for r in self.conn.execute("PRAGMA table_info(prints)")}
        for name, kind in (("file_path", "TEXT NOT NULL DEFAULT ''"),       # avant la 1.11
                           ("file_key", "TEXT NOT NULL DEFAULT ''"),        # avant la 1.13
                           ("file_size", "INTEGER NOT NULL DEFAULT 0"), ("file_model", "INTEGER NOT NULL DEFAULT 0"),
                           ("project_id", "INTEGER REFERENCES projects(id) ON DELETE SET NULL"),   # avant la 1.14
                           ("project_set", "INTEGER NOT NULL DEFAULT 0")):
            if name not in have:
                self.conn.execute(f"ALTER TABLE prints ADD COLUMN {name} {kind}")
        if "pinned" not in {r["name"] for r in self.conn.execute("PRAGMA table_info(files)")}:      # avant la 1.24
            self.conn.execute("ALTER TABLE files ADD COLUMN category TEXT NOT NULL DEFAULT ''")
            self.conn.execute("ALTER TABLE files ADD COLUMN pinned INTEGER NOT NULL DEFAULT 0")
        for table in ("spools", "barcodes"):      # avant la 1.37 ; « spool » avec bobine, « refill » recharge, vide si non précisé
            if "format" not in {r["name"] for r in self.conn.execute(f"PRAGMA table_info({table})")}:
                self.conn.execute(f"ALTER TABLE {table} ADD COLUMN format TEXT NOT NULL DEFAULT ''")
        if "dried_at" not in {r["name"] for r in self.conn.execute("PRAGMA table_info(spools)")}:      # avant la 1.43 ; dernier séchage noté
            self.conn.execute("ALTER TABLE spools ADD COLUMN dried_at INTEGER")
        if "made_folders" not in before:         # avant la 1.28
            self.conn.execute("INSERT OR IGNORE INTO made_folders SELECT DISTINCT folder FROM files WHERE category != ''")

    def __enter__(self):
        """Transaction ; réentrante dans un même fil."""
        self.lock.acquire()
        self._depth = getattr(self, "_depth", 0) + 1
        if self._depth == 1:
            self.conn.execute("BEGIN IMMEDIATE")
        return self

    def __exit__(self, exc_type, *_):
        try:
            self._depth -= 1
            if self._depth == 0:
                self.conn.execute("ROLLBACK" if exc_type else "COMMIT")
        finally:
            self.lock.release()

    def run(self, sql, args=()):
        with self.lock:
            return self.conn.execute(sql, args)

    def all(self, sql, args=()) -> list[dict]:
        with self.lock:
            return [dict(r) for r in self.conn.execute(sql, args).fetchall()]

    def one(self, sql, args=()) -> dict | None:
        with self.lock:
            row = self.conn.execute(sql, args).fetchone()
            return dict(row) if row else None

    def settings(self) -> dict:
        return {**DEFAULTS, **{r["key"]: r["value"] for r in self.all("SELECT * FROM settings")}}

    def set_settings(self, values: dict):
        with self:
            for key, value in values.items():
                self.run("INSERT INTO settings VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                         (key, str(value)))

    def spools(self) -> list[dict]:
        return self.all(SPOOL_SELECT + " ORDER BY s.archived, s.material, s.color_name, s.id")

    def spool(self, spool_id) -> dict | None:
        return self.one(SPOOL_SELECT + " WHERE s.id = ?", (spool_id,))

    def slots(self) -> dict[int, int]:
        return {r["slot"]: r["spool_id"] for r in self.all("SELECT * FROM slots WHERE spool_id IS NOT NULL")}

    def assign_slot(self, slot: int, spool_id: int | None):
        """Une bobine n'est qu'à un seul endroit à la fois."""
        with self:
            self.run("DELETE FROM slots WHERE slot = ? OR spool_id = ?", (slot, spool_id))
            if spool_id is not None:
                self.run("INSERT INTO slots VALUES (?, ?)", (slot, spool_id))
                # L'impression en cours attendait peut-être de savoir quelle bobine est là.
                self.run("""UPDATE usages SET spool_id = ? WHERE slot = ? AND spool_id IS NULL AND print_id IN
                            (SELECT id FROM prints WHERE ended_at IS NULL)""", (spool_id, slot))
