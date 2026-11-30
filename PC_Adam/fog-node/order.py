"""Ordre de fabrication : quotas par machine et redistribution du reste (fonctions pures).

Une commande porte sur un nombre total de pièces pour la ligne. Chaque machine compte
les pièces qu'elle a déjà faites. Son quota = pièces déjà faites + sa part de ce qui
reste à faire. Quand une machine s'arrête (panne, machine hors ligne), sa part restante
est redistribuée aux machines qui travaillent, au prorata de leur cadence.
"""

from __future__ import annotations

from typing import Dict, Mapping

from plan import CAPACITY, line_plan

# Etat « machine hors ligne » (processus machine arrêté) : ne produit plus rien.
OFFLINE = "HORS_LIGNE"


def split_integer(total: int, weights: Mapping[str, float]) -> Dict[str, int]:
    """Répartit `total` pièces entières au prorata de `weights` (méthode du plus grand reste).

    Les poids nuls ou négatifs reçoivent 0. Le résultat somme exactement à `total`
    dès qu'au moins un poids est positif. Égalité de reste : ordre alphabétique.
    """
    total = max(int(total), 0)
    result = {machine: 0 for machine in weights}
    positive = {machine: float(w) for machine, w in weights.items() if float(w) > 0.0}
    weight_sum = sum(positive.values())
    if total == 0 or weight_sum <= 0.0:
        return result
    raw = {machine: total * w / weight_sum for machine, w in positive.items()}
    floors = {machine: int(value) for machine, value in raw.items()}
    leftover = total - sum(floors.values())
    by_remainder = sorted(
        positive, key=lambda machine: (-(raw[machine] - floors[machine]), machine)
    )
    for machine in by_remainder[:leftover]:
        floors[machine] += 1
    result.update(floors)
    return result


def even_quotas(total: int, machines) -> Dict[str, int]:
    """Quotas de départ : la commande coupée en parts égales (ex. 300 -> 100/100/100)."""
    return split_integer(total, {machine: 1.0 for machine in machines})


def quota_weights(states: Mapping[str, str], line_target: float = 120.0) -> Dict[str, float]:
    """Poids de répartition = cadence prévue par le plan de ligne pour chaque machine.

    Une machine en PANNE, DEAD ou hors ligne a un poids nul. Avec des poids égaux à la
    cadence, toutes les machines qui travaillent finissent leur part à peu près ensemble.
    """
    usable = {
        machine: (state if state in CAPACITY else "PANNE")
        for machine, state in states.items()
    }
    return line_plan(line_target, usable)[1]


def assign_quotas(
    total: int,
    produced: Mapping[str, int],
    weights: Mapping[str, float],
) -> Dict[str, int]:
    """Quota = déjà fait + part du reste. Une machine de poids nul garde quota = déjà fait.

    Si aucune machine ne peut travailler, le reste n'est attribué à personne (il sera
    redistribué quand une machine repartira).
    """
    done = {machine: max(int(produced.get(machine, 0)), 0) for machine in weights}
    remaining = max(int(total) - sum(done.values()), 0)
    shares = split_integer(remaining, weights)
    return {machine: done[machine] + shares[machine] for machine in weights}


def transferred_pieces(old: Mapping[str, int], new: Mapping[str, int]) -> int:
    """Nombre de pièces qui ont changé de machine entre deux répartitions."""
    return int(sum(max(int(new.get(m, 0)) - int(old.get(m, 0)), 0) for m in new))


def rescued_pieces(
    old: Mapping[str, int],
    new: Mapping[str, int],
    states: Mapping[str, str],
) -> int:
    """Pièces retirées à des machines arrêtées (panne, hors ligne) et confiées aux autres."""
    return int(
        sum(
            max(int(old.get(m, 0)) - int(new.get(m, 0)), 0)
            for m in new
            if CAPACITY.get(states.get(m, ""), 0.0) <= 0.0
        )
    )


def remaining_by_machine(
    quotas: Mapping[str, int],
    produced: Mapping[str, int],
) -> Dict[str, int]:
    """Pièces qu'il reste à faire à chaque machine (jamais négatif)."""
    return {
        machine: max(int(quota) - int(produced.get(machine, 0)), 0)
        for machine, quota in quotas.items()
    }
