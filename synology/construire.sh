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
cp "$HERE/../app/static/app.js" "$HERE/../app/static/threemf.js" "$HERE/../app/static/recolor.js" "$HERE/../app/static/scan.js" "$HERE/../app/static/quagga.min.js" "$HERE/../app/static/labels.js" "$HERE/../app/static/qrcode.js" "$HERE/../app/static/jsqr.js" "$HERE/../app/static/stock.js" "$HERE/../app/static/care.js" "$HERE/../app/static/costs.js" "$HERE/../app/static/shopping.js" "$HERE/../app/static/launch.js" "$HERE/../app/static/drying.js" "$HERE/../app/static/stats.js" "$HERE/../app/static/intake.js" "$HERE/../app/static/parts.js" "$HERE/../app/static/camera.js" "$HERE/../app/static/icon.svg" "$W/p/ui/"
# Jamais de « style.css » dans ui/ : DSM charge ce fichier dans son propre bureau, et nos règles en déforment les icônes.
cp "$HERE/../app/static/style.css" "$W/p/ui/makerdesk.css"
sed "s#/static/\(app.js\|threemf.js\|recolor.js\|scan.js\|labels.js\|stock.js\|care.js\|costs.js\|shopping.js\|launch.js\|drying.js\|stats.js\|intake.js\|parts.js\|camera.js\|icon.svg\)#\1?v=$VERSION#; s#/static/style.css#makerdesk.css?v=$VERSION#" "$HERE/../app/static/index.html" > "$W/p/ui/index.html"
[ ! -e "$W/p/ui/style.css" ] || { echo "ui/style.css serait chargé par le bureau de DSM" >&2; exit 1; }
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
script = open(f"{source}/dossier_uifile.sh", encoding="utf-8").read()
for name, note in (
        ("install", "« @NOM@ » est proposé d'office. Un dossier absent de la liste est créé. Pour un dossier existant, l'application reçoit le droit de le lire et d'y écrire. Elle n'y déplace pas et n'y efface pas vos fichiers."),
        ("upgrade", "Gardez « @NOM@ » pour ne rien changer. Avec un autre dossier, les copies faites par l'application y sont déplacées. L'ancien dossier reste en place, avec ses sauvegardes de la base et vos autres fichiers.")):
    open(f"{out}/{name}_uifile.sh", "w", encoding="utf-8").write(script.replace("@PAGE@", page.replace("@NOTE@", note)))
page = open(f"{source}/uninstall.json", encoding="utf-8").read().strip()
json.loads(page)
script = open(f"{source}/uninstall_uifile.sh", encoding="utf-8").read().replace("@PAGE@", page)
open(f"{out}/uninstall_uifile.sh", "w", encoding="utf-8").write(script)
P
chmod 755 "$W/s/WIZARD_UIFILES" "$W/s/WIZARD_UIFILES/"*
chmod 644 "$W/s/INFO" "$W/s/conf/privilege" "$W/s/conf/resource"
tar -C "$W/s" --owner=0 --group=0 -cf "$OUT/SuiviFilament-$VERSION.spk" INFO package.tgz scripts conf WIZARD_UIFILES PACKAGE_ICON.PNG PACKAGE_ICON_256.PNG
rm -rf "$W"
