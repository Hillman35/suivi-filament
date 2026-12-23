#!/bin/sh
# Construit l'image disque pour Mac à puce Apple : sh mac/construire.sh dossier-de-sortie
set -e
mkdir -p "$1"; OUT=$(cd "$1" && pwd); HERE=$(cd "$(dirname "$0")" && pwd); VERSION=$(cat "$HERE/../windows/VERSION")
B="$HERE/build"; rm -rf "$B"; mkdir -p "$B/icone.iconset" "$B/image"
for n in 16 32 128 256; do sips -z $n $n "$HERE/../synology/PACKAGE_ICON_256.PNG" --out "$B/icone.iconset/icon_${n}x${n}.png" > /dev/null; done
iconutil -c icns "$B/icone.iconset" -o "$B/icone.icns"
python3 -m PyInstaller --noconfirm --clean --distpath "$B/dist" --workpath "$B/work" "$HERE/SuiviFilament.spec"
codesign --verify --deep --strict "$B/dist/Suivi filament.app"
ditto "$B/dist/Suivi filament.app" "$B/image/Suivi filament.app"
ln -s /Applications "$B/image/Applications"
hdiutil create -quiet -volname "Suivi filament" -srcfolder "$B/image" -ov -format UDZO "$OUT/SuiviFilament-Mac-$VERSION.dmg"
