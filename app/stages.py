"""Étape en cours d'une impression : chauffe, nivellement, purge… L'imprimante n'envoie que des numéros.

« stg_cur » : étape en cours. « stg » : étapes prévues avant la première couche. « ams_status » : détail d'un changement
de filament. Les numéros sont ceux de Bambu Studio (get_stage_string dans DeviceManager.cpp, AmsStatusMain dans DevDefs.h)."""
from __future__ import annotations

PRINTING = 0
NAMES = {
    0: "Impression", 1: "Nivellement du plateau", 2: "Chauffe du plateau", 3: "Compensation des vibrations", 4: "Changement de filament",
    5: "Pause prévue dans le fichier", 6: "Pause : plus de filament", 7: "Chauffe de la buse", 8: "Calibration du débit dynamique",
    9: "Balayage de la surface du plateau", 10: "Inspection de la première couche", 11: "Identification du plateau",
    12: "Calibration du micro-lidar", 13: "Mise à l'origine de la tête", 14: "Nettoyage de la buse",
    15: "Vérification de la température de la buse", 16: "Pause demandée", 17: "Pause : capot avant tombé", 18: "Calibration du micro-lidar",
    19: "Calibration du débit", 20: "Pause : température de la buse anormale", 21: "Pause : température du plateau anormale",
    22: "Retrait du filament", 23: "Pause : perte de pas", 24: "Chargement du filament", 25: "Réduction du bruit des moteurs",
    26: "Pause : AMS déconnecté", 27: "Pause : ventilateur de la tête trop lent", 28: "Pause : température du caisson anormale",
    29: "Refroidissement du caisson", 30: "Pause prévue dans le fichier", 31: "Démonstration du bruit des moteurs",
    32: "Pause : filament collé à la buse", 33: "Pause : erreur du coupe-filament", 34: "Pause : défaut de première couche",
    35: "Pause : buse bouchée", 36: "Mesure de la précision", 37: "Amélioration de la précision", 38: "Mesure de la précision",
    39: "Calibration du décalage des buses", 40: "Nivellement du plateau à chaud", 41: "Vérification du levier de la tête",
    42: "Vérification de la porte et du capot", 43: "Calibration du laser", 44: "Vérification du plateau", 45: "Vérification de la caméra",
    46: "Calibration de la caméra", 47: "Nivellement du plateau, phase 1", 48: "Nivellement du plateau, phase 2", 49: "Chauffe du caisson",
    50: "Ajustement de la température du plateau", 51: "Lignes de calibration", 52: "Vérification du filament",
    53: "Calibration de la caméra", 54: "Attente de la température du plateau", 55: "Vérification de la position du filament",
    56: "Calibration du module de découpe", 57: "Mesure de la surface", 58: "Stabilisation de la température",
    59: "Mise à l'origine du porte-lame", 60: "Calibration de la caméra", 61: "Calibration du porte-lame",
    62: "Essai de prise de la tête", 63: "Attente de la température du caisson", 64: "Préparation de la tête",
    65: "Calibration de la détection de filament collé", 66: "Purification de l'air du caisson", 67: "Mesure de l'accessoire rotatif",
    68: "Déplacement vers la goulotte de purge", 69: "Refroidissement de la buse", 70: "Déplacement au centre du plateau",
    71: "Réglage des arcs", 72: "Identification de la tête", 73: "Vérification de l'alignement du plateau",
    74: "Recherche d'objets sur le plateau", 75: "Recherche d'objets sous le plateau", 76: "Purge avant l'impression", 77: "Préparation de l'AMS",
}
SWAP = 1            # octet haut de « ams_status » : changement de filament. L'octet bas dit où il en est.
SWAPS = {2: "Chauffe de la buse", 3: "Coupe du filament", 4: "Retrait de l'ancien filament", 5: "Arrivée du nouveau filament",
         6: "Arrivée du nouveau filament", 7: "Purge de l'ancien filament", 8: "Vérification de la position", 11: "Vérification de la position"}
SWAPPING = {None, -1, 255, PRINTING, 4, 22, 24}     # étapes que ce détail peut préciser


def to_int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


class Stages:
    def __init__(self):
        self.plan: list[int] = []
        self.at: int | None = None          # position dans le plan

    def update(self, state: dict):
        plan = state.get("stg")
        plan = [n for n in map(to_int, plan if isinstance(plan, list) else []) if n in NAMES and n != PRINTING]
        if plan != self.plan or state.get("gcode_state") not in ("PREPARE", "SLICING", "RUNNING", "PAUSE"):
            self.plan, self.at = plan, None
        now = to_int(state.get("stg_cur"))
        if now in self.plan:                # une étape peut revenir deux fois : on cherche d'abord vers l'avant
            start = self.at or 0
            self.at = self.plan.index(now, start if now in self.plan[start:] else 0)

    def view(self, state: dict) -> dict | None:
        """L'étape en cours, et la liste des étapes de préparation tant que la première couche n'a pas commencé."""
        if state.get("gcode_state") not in ("PREPARE", "SLICING", "RUNNING", "PAUSE"):
            return None
        now, swap = to_int(state.get("stg_cur")), to_int(state.get("ams_status")) or 0
        text = NAMES.get(now, "")
        if now in SWAPPING and swap >> 8 == SWAP:
            text = SWAPS.get(swap & 0xFF, NAMES[4])
        layer, layers = to_int(state.get("layer_num")) or 0, to_int(state.get("total_layer_num")) or 0
        preparing = now in self.plan and self.at is not None and layer < 1
        return {"now": text, "layer": layer if 0 < layer <= layers else None, "layers": layers or None,
                "plan": [NAMES[n] for n in self.plan] if preparing else [], "at": self.at if preparing else None}
