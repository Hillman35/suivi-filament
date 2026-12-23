#!/bin/sh
# Construit le paquet : sh synology/construire.sh 1.0.0-0001 dossier-de-sortie
set -e
VERSION=$1; OUT=$(cd "$2" && pwd); HERE=$(cd "$(dirname "$0")" && pwd); W=$(mktemp -d)
mkdir -p "$W/p/lib" "$W/s"
# Dernières versions compatibles avec le Python 3.8 de DSM 7, sans code compilé : le paquet marche sur tous les processeurs.
python3 -m pip install -q --no-compile --no-deps --target "$W/p/lib" flask==3.0.3 werkzeug==3.0.6 jinja2==3.1.6 \
    itsdangerous==2.2.0 click==8.1.8 blinker==1.8.2 waitress==3.0.0 paho-mqtt==2.1.0 markupsafe==2.1.5 \
    importlib-metadata==8.5.0 zipp==3.20.2
find "$W/p/lib" -name '*.so' -delete; rm -rf "$W/p/lib/bin"
cp -r "$HERE/../app" "$HERE/ui" "$W/p/"; # La page est servie par DSM lui-même ; le numéro de version évite de garder l'ancienne en mémoire.
cp "$HERE/../app/static/app.js" "$HERE/../app/static/threemf.js" "$HERE/../app/static/scan.js" "$HERE/../app/static/quagga.min.js" "$HERE/../app/static/style.css" "$HERE/../app/static/icon.svg" "$W/p/ui/"
sed "s#/static/\(app.js\|threemf.js\|scan.js\|style.css\|icon.svg\)#\1?v=$VERSION#" "$HERE/../app/static/index.html" > "$W/p/ui/index.html"
find "$W/p" -name __pycache__ -prune -exec rm -rf {} +
echo "$VERSION" > "$W/p/app/version.txt"
chmod -R u=rwX,go=rX "$W/p"
tar -C "$W/p" --owner=0 --group=0 -czf "$W/s/package.tgz" app lib ui
cp -r "$HERE/scripts" "$HERE/conf" "$HERE"/PACKAGE_ICON*.PNG "$W/s/"
sed "s/@VERSION@/$VERSION/; s/@MD5@/$(md5sum "$W/s/package.tgz" | cut -d' ' -f1)/" "$HERE/INFO.in" > "$W/s/INFO"
python3 - "$HERE/assistant" "$W/s/WIZARD_UIFILES" <<'P'
import json, os, sys
source, out = sys.argv[1:]
os.makedirs(out)
page = open(f"{source}/page.json", encoding="utf-8").read().strip()
json.loads(page)
new = page.replace("@NOM@", "SuiviFilament").replace("@NOTE@", "S'il n'existe pas, DSM le crée. S'il existe déjà, l'application reçoit le droit d'y écrire, sans toucher à vos fichiers.")
open(f"{out}/install_uifile", "w", encoding="utf-8").write(new + "\n")
page = page.replace("@NOTE@", "Gardez ce nom pour ne rien changer. Avec un autre nom, les fichiers 3MF sont déplacés dans le nouveau dossier. L'ancien dossier reste en place, avec ses sauvegardes de la base.")
script = open(f"{source}/upgrade_uifile.sh", encoding="utf-8").read().replace("@PAGE@", page)
open(f"{out}/upgrade_uifile.sh", "w", encoding="utf-8").write(script)
page = open(f"{source}/uninstall.json", encoding="utf-8").read().strip()
json.loads(page)
script = open(f"{source}/uninstall_uifile.sh", encoding="utf-8").read().replace("@PAGE@", page)
open(f"{out}/uninstall_uifile.sh", "w", encoding="utf-8").write(script)
P
chmod 755 "$W/s/WIZARD_UIFILES" "$W/s/WIZARD_UIFILES/upgrade_uifile.sh" "$W/s/WIZARD_UIFILES/uninstall_uifile.sh"; chmod 644 "$W/s/WIZARD_UIFILES/install_uifile"
chmod 644 "$W/s/INFO" "$W/s/conf/privilege" "$W/s/conf/resource"
tar -C "$W/s" --owner=0 --group=0 -cf "$OUT/SuiviFilament-$VERSION.spk" INFO package.tgz scripts conf WIZARD_UIFILES PACKAGE_ICON.PNG PACKAGE_ICON_256.PNG
rm -rf "$W"
