#!/bin/sh
# Avertissement affiché par le Centre de paquets avant la désinstallation.
VAR="${SYNOPKG_PKGVAR:-/var/packages/SuiviFilament/var}"
NAME=$(head -n 1 "$VAR/partage" 2>/dev/null | tr -cd 'A-Za-z0-9_. -')
sed "s/@NOM@/${NAME:-SuiviFilament}/g" > "$SYNOPKG_TEMP_LOGFILE" <<'PAGE'
@PAGE@
PAGE
exit 0
