#!/bin/sh
# Prépare la publication d'une version : sh synology/publier.sh 1.4.0-0006 "Ce qui change"
# Construit le paquet dans paquets/ et écrit la fiche lue par le NAS. Il reste à faire le commit et le push.
set -e
cd "$(dirname "$0")/.."
mkdir -p paquets   # les anciens paquets restent : DSM peut garder leur lien plusieurs heures
sh synology/construire.sh "$1" paquets
cp synology/ui/images/suivi-72.png paquets/icone-72.png; cp synology/ui/images/suivi-256.png paquets/icone-256.png
python3 - "$1" "$2" <<'P'
import hashlib, json, sys
version, changes = sys.argv[1:]
name = f"SuiviFilament-{version}.spk"
raw = open(f"paquets/{name}", "rb").read()
json.dump({"version": version, "file": name, "md5": hashlib.md5(raw).hexdigest(), "size": len(raw), "changelog": changes},
          open("paquets/index.json", "w", encoding="utf-8"), ensure_ascii=False, indent=2)
P
