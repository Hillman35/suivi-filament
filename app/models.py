"""Ce qui change d'une imprimante Bambu Lab à l'autre, pour adapter les réglages et les textes.

Relevé dans les fichiers « resources/printers » de Bambu Studio. Les bobines, elles, sont lues dans les messages de
l'imprimante (voir tracker.py) : un modèle absent de cette liste est suivi aussi, avec des textes plus généraux."""
from __future__ import annotations

SD, USB = "carte SD", "clé USB"

# nom : (numéro de série, codes internes, support des fichiers, réglage de stockage dans Bambu Studio)
# Réglage : False s'il n'existe pas, car l'imprimante range toujours les fichiers sur sa carte ; None si on ne sait pas.
_TABLE = {
    "A1": ("039", ("N2S",), SD, False),
    "A1 mini": ("030", ("N1",), SD, False),
    "A2L": ("26A", ("N9",), SD, False),
    "P1P": ("01S", ("C11",), SD, False),
    "P1S": ("01P", ("C12",), SD, False),
    "P2S": ("22E", ("N7",), USB, True),
    "P3C": ("331", ("N11",), USB, True),
    "X1": ("00W", ("3DPrinter-X1", "BL-P002"), SD, True),
    "X1 Carbon": ("00M", ("3DPrinter-X1-Carbon", "BL-P001"), SD, True),
    "X1E": ("03W", ("C13",), SD, None),
    "X2D": ("20P", ("N6",), USB, True),
    "H2S": ("093", ("O1S",), USB, True),
    "H2D": ("094", ("O1D",), USB, True),
    "H2D Pro": ("239", ("O1E", "O2D"), USB, True),
    "H2C": ("31B", ("O1C", "O1C2"), USB, True),
    "H3C": ("32X", ("N10",), USB, True),
}
CODES = {code: name for name, row in _TABLE.items() for code in row[1]}
PREFIXES = {row[0]: name for name, row in _TABLE.items()}
# Bambu Studio y range le fichier dans la mémoire interne, que l'application ne peut pas lire, quel que soit le réglage de stockage.
# Relevé par des utilisateurs (bambuddy-wiki, troubleshooting.md, décembre 2026) ; par prudence, de même pour les modèles à clé USB plus récents.
INTERNAL = {name for name, row in _TABLE.items() if row[2] == USB}
SEND = ("Dans Bambu Studio, le bouton Imprimer garde en général le fichier dans la mémoire interne, que l'application ne peut pas lire. "
        "Choisissez plutôt Envoyer, puis Externe, et lancez l'impression depuis l'écran de l'imprimante")
OPTION = "l'option « Store sent files on external storage » de Bambu Studio"


def profile(name: str) -> dict:
    """« support » est toujours féminin : « la … », « sur la … »."""
    _, _, support, option = _TABLE.get(name, ("", (), "", None))
    need = f"il faut une {support or 'carte SD ou une clé USB, selon le modèle,'} dans l'imprimante"
    if name in INTERNAL:
        need += f". {SEND}. Sinon, joignez le fichier découpé à l'impression, dans l'Historique"
    elif option is False:
        need += ". Elle y range les fichiers d'elle-même, sans réglage"
    elif option:
        need += f" et {OPTION} activée"
    else:
        need += f" et, si elle est proposée, {OPTION} activée"
    # « open » : plateau mobile et portique ouvert ; « box » : caisson.
    return {"frame": "open" if name.startswith("A") else "box" if name in _TABLE else "", "lite": name in ("A1", "A1 mini"),
            "support": support or "mémoire externe", "need": f"Pour connaître le poids des impressions, {need}.",
            # Les deux buses de la X2D ne sont pas nommées par leur côté.
            "nozzles": {"254": "principale", "255": "auxiliaire"} if name == "X2D" else {"254": "gauche", "255": "droite"}}


def check(name: str) -> str:
    """Que vérifier quand un fichier d'impression n'est pas lisible."""
    _, _, support, option = _TABLE.get(name, ("", (), "", None))
    text = f"Vérifiez la {support or 'carte SD ou la clé USB'} de l'imprimante"
    if name in INTERNAL:
        return f"{text}. {SEND}."
    return text + ("." if option is False else f" et {OPTION}.")
