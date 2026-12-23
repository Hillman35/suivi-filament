"""Machine qui héberge l'application : un NAS (ou un conteneur), un PC sous Windows ou un Mac."""
import os
import sys

_name = os.environ.get("SUIVI_SYSTEME") or ("nt" if os.name == "nt" else sys.platform)       # la variable sert aux essais
WINDOWS = _name == "nt"
MAC = _name == "darwin"
PERSONAL = WINDOWS or MAC           # l'application ne sert que l'ordinateur où elle tourne
MACHINE = "PC" if WINDOWS else "Mac" if MAC else "NAS"
