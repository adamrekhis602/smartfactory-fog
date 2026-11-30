"""Heartbeat, élection du superviseur et reprise des postes orphelins (fonctions pures)."""

TIMEOUT = 6.0  # s sans heartbeat avant de déclarer un pair mort (3 heartbeats manqués)


def alive_nodes(last_seen, now, me):
    """last_seen = {"B": 1790000100.0, ...} (dernier heartbeat reçu par pair)."""
    alive = {n for n, t in last_seen.items() if now - t <= TIMEOUT}
    alive.add(me)  # je me compte toujours vivant
    return alive


def elect_leader(alive):
    """Superviseur = plus petit identifiant vivant. Tous les nœuds appliquent la même règle."""
    return min(alive)


def station_owner(machine, nodes, alive):
    """Nœud responsable de la sécurité d'un poste.

    Normalement c'est son nœud « maison » (même identifiant que le poste). S'il est mort,
    c'est le suivant vivant dans l'anneau `nodes` (A -> B -> C -> A). Règle déterministe :
    tous les nœuds désignent le même adoptant sans négociation.
    Retourne None si plus aucun nœud n'est vivant.
    """
    start = nodes.index(machine)
    for i in range(len(nodes)):
        candidate = nodes[(start + i) % len(nodes)]
        if candidate in alive:
            return candidate
    return None


def my_stations(me, nodes, alive):
    """Postes dont je dois m'occuper (le mien + les orphelins que j'adopte)."""
    return [m for m in nodes if station_owner(m, nodes, alive) == me]
