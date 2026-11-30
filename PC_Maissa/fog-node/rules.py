"""Machine à états d'un poste (fonctions pures, testables sans réseau).

Nouveauté par rapport au dossier : HYSTÉRÉSIS sur l'alerte de maintenance.
Sans elle, réduire la charge ralentit la dérive, le temps restant remonte au-dessus
de 60 s, le poste repasse NORMAL, la charge remonte... et l'état oscille.
"""

VIB_CRITICAL = 7.0     # mm/s : seuil de panne
TTC_WARNING = 60.0     # s : on entre en alerte si la panne est prévue sous 60 s
TTC_RECOVERY = 120.0   # s : on ne sort de l'alerte qu'au-delà de 120 s (hystérésis)


def update_warning(ttc, warning_active):
    """Alerte de maintenance avec hystérésis. Retourne True/False.

    ttc = temps restant avant panne (s) ou None si la tendance ne monte pas.
    """
    if ttc is None:
        return False
    limit = TTC_RECOVERY if warning_active else TTC_WARNING
    return ttc < limit


def next_state(vibration, human_present, warning):
    """Priorité : PANNE > RALENTI > ATTENTION > NORMAL."""
    if vibration >= VIB_CRITICAL:
        return "PANNE"
    if human_present:
        return "RALENTI"
    if warning:
        return "ATTENTION"
    return "NORMAL"
