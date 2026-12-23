#!/bin/sh
PKG=/var/packages/SuiviFilament
PY=$(cat "$PKG/var/python" 2>/dev/null)
[ -x "$PY" ] || PY=/usr/bin/python3
exec "$PY" -I "$PKG/target/app/dsm_cgi.py"
