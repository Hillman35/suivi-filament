"""Machine qui héberge l'application : un NAS (ou un conteneur), ou un PC sous Windows."""
import os

WINDOWS = os.environ.get("SUIVI_SYSTEME", os.name) == "nt"       # la variable sert aux essais
MACHINE = "PC" if WINDOWS else "NAS"
