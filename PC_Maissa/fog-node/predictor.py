"""Prédiction du temps avant panne (régression linéaire, fonctions pures)."""

MIN_SAMPLES = 5      # en dessous, pas assez de points pour une pente fiable
NOISE_SLOPE = 0.005  # unité/s : pentes plus faibles = bruit, on les ignore


def slope(samples):
    """Pente (unité/seconde) par moindres carrés. samples = [(t, valeur), ...]"""
    n = len(samples)
    if n < MIN_SAMPLES:
        return 0.0
    tm = sum(t for t, _ in samples) / n
    vm = sum(v for _, v in samples) / n
    num = sum((t - tm) * (v - vm) for t, v in samples)
    den = sum((t - tm) ** 2 for t, _ in samples)
    return num / den if den else 0.0


def time_to_threshold(samples, threshold):
    """Secondes avant d'atteindre le seuil, ou None si la tendance ne monte pas."""
    s = slope(samples)
    if s <= NOISE_SLOPE:
        return None
    return max(0.0, (threshold - samples[-1][1]) / s)
