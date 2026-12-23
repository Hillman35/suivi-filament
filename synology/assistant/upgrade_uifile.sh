#!/bin/sh
# Écran de mise à jour : le même qu'à l'installation, rempli avec le nom actuel. Lancé par DSM avant la mise à jour.
VAR="${SYNOPKG_PKGVAR:-/var/packages/SuiviFilament/var}"
NAME=$(head -n 1 "$VAR/partage" 2>/dev/null | tr -cd 'A-Za-z0-9_. -')
sed "s/@NOM@/${NAME:-SuiviFilament}/" > "$SYNOPKG_TEMP_LOGFILE" <<'PAGE'
@PAGE@
PAGE
exit 0
