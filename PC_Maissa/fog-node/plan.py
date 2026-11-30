"""Plan de ligne : répartition de charge entre machines identiques et parallèles.

Le système n'est plus une chaîne en série : il s'agit de 3 cellules identiques
alimentées par un flux partagé. L'objectif global est 120 pièces/min, soit 40 par
machine.
"""

STEPS = 1          # 3 machines identiques, flux partagé : pas d'étapes en série

# Capacité utile (pièces / min) selon l'état d'un poste
CAPACITY = {"NORMAL": 54.0, "ATTENTION": 27.0, "RALENTI": 15.0, "PANNE": 0.0, "DEAD": 0.0}


def effective_states(reported, machines, alive):
    """Transforme les derniers états reçus en états exploitables.

    reported = {"A": {"status": "NORMAL", "owner": "A", "ts": 1790000000.0}, ...}
    Un poste sans état connu, ou dont le dernier propriétaire n'est pas vivant, est DEAD.
    Les timestamps sont conservés pour les logs et ne participent pas à la décision.
    """
    out = {}
    for m in machines:
        msg = reported.get(m)
        owner = msg.get("owner") if msg is not None else None
        out[m] = "DEAD" if msg is None or owner not in alive else msg["status"]
    return out


def line_plan(target, states):
    """states = {"A": "NORMAL", "B": "PANNE", ...} -> (débit pièces/min, charge par poste)."""
    caps = {m: CAPACITY[s] for m, s in states.items()}
    total = sum(caps.values())
    if total == 0:
        return 0.0, {m: 0.0 for m in states}
    rate = min(target, total)
    work = {m: round(rate * c / total, 1) for m, c in caps.items()}
    return float(rate), work


def baseline_rate(target, states):
    """Débit sans collaboration : chaque machine garde sa part fixe, le surplus est perdu.

    Avec 3 machines identiques, chaque machine reçoit en moyenne `target / 3` pièces/min ;
    le débit maximal sur une machine est sa capacité locale.
    """
    n_machines = len(states)
    if n_machines == 0:
        return 0.0
    target_per_machine = target / n_machines
    return sum(min(target_per_machine, CAPACITY[s]) for s in states.values())


def pieces_saved_per_min(target, states):
    rate, _ = line_plan(target, states)
    return max(rate - baseline_rate(target, states), 0.0)
