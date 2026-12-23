#!/bin/sh
# Écran d'installation et de mise à jour : liste des dossiers partagés du NAS, avec la possibilité de taper un nouveau nom.
# Lancé par DSM avant l'opération, avec les droits du paquet. La liste est écrite ici plutôt que demandée à DSM (api_store),
# qui sélectionne d'office le premier dossier partagé : un clic trop rapide donnerait accès à un dossier non choisi.
ROOT="$SUIVI_RACINE"      # vide sur le NAS ; sert aux essais

# Noms acceptés par la page, sans ce qui casserait le JSON ou sed.
usable() {
    grep -v '[][!"#$%&'"'"'()*+,/:;<=>?@\\^`{}|~]' | grep -v -e '^[-. ]' -e '[. ]$' -e '^$' | grep -v -i -x -e home -e homes -e 'lost+found'
}

NAME=
for file in "$ROOT${SYNOPKG_PKGVAR:-/var/packages/SuiviFilament/var}/partage" "$ROOT"/volume[0-9]*/@appdata/SuiviFilament/partage; do
    [ -r "$file" ] && NAME=$(head -n 1 "$file" | usable) && break
done
NAME="${NAME:-SuiviFilament}"

LIST=$(for path in "$ROOT"/volume[0-9]*/*/; do
    path="${path%/}"
    [ -d "$path" ] && [ ! -L "$path" ] && printf '%s\n' "${path##*/}"
done | usable | grep -v -x -F -e "$NAME" | sort -f -u | sed 's/.*/, ["&"]/' | tr -d '\n')

sed -e "s/@NOM@/$NAME/" -e "s/\"@LISTE@\"/[[\"$NAME\"]$LIST]/" > "$SYNOPKG_TEMP_LOGFILE" <<'PAGE'
@PAGE@
PAGE
exit 0
