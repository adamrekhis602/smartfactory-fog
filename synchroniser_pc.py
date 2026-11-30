"""Garde le code identique dans les 3 dossiers PC (PC_Adam, PC_Maissa, PC_Ons).

Le code (noeud Fog, machine, scripts, tests, lanceurs) doit être le même sur les 3 PC ;
seuls quelques fichiers sont propres à chaque PC et ne sont jamais copiés :
config.bat, README.md, le guide PDF et les scripts du broker (PC d'Adam).

    python synchroniser_pc.py --verifier            # liste les différences (code de sortie 1 si besoin)
    python synchroniser_pc.py --depuis PC_Ons       # copie le code de PC_Ons vers les 2 autres
"""

from __future__ import annotations

import argparse
import filecmp
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PCS = ("PC_Adam", "PC_Maissa", "PC_Ons")
PROPRES_AU_PC = {"config.bat", "README.md", "0_lancer_broker.bat", "0_ouvrir_pare_feu.bat"}
IGNORES = {".venv", "__pycache__", ".pytest_cache"}


def fichiers_partages(dossier: Path) -> set[Path]:
    """Chemins relatifs des fichiers communs aux 3 PC dans `dossier`."""
    result = set()
    for chemin in dossier.rglob("*"):
        relatif = chemin.relative_to(dossier)
        if not chemin.is_file() or any(part in IGNORES for part in relatif.parts):
            continue
        if len(relatif.parts) == 1 and (
            relatif.name in PROPRES_AU_PC or relatif.name.startswith("Guide_PC_")
        ):
            continue
        result.add(relatif)
    return result


def differences(source: Path, cible: Path) -> list[str]:
    attendus = fichiers_partages(source)
    presents = fichiers_partages(cible)
    lignes = []
    for relatif in sorted(attendus):
        if relatif not in presents:
            lignes.append(f"manquant  {cible.name}/{relatif.as_posix()}")
        elif not filecmp.cmp(source / relatif, cible / relatif, shallow=False):
            lignes.append(f"différent {cible.name}/{relatif.as_posix()}")
    for relatif in sorted(presents - attendus):
        lignes.append(f"en trop   {cible.name}/{relatif.as_posix()} (absent de {source.name})")
    return lignes


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--depuis", choices=PCS, default="PC_Ons",
                        help="dossier de référence (défaut : PC_Ons)")
    parser.add_argument("--verifier", action="store_true",
                        help="ne copie rien, affiche seulement les différences")
    args = parser.parse_args()

    source = ROOT / args.depuis
    cibles = [ROOT / pc for pc in PCS if pc != args.depuis]
    total = 0
    for cible in cibles:
        lignes = differences(source, cible)
        total += len(lignes)
        for ligne in lignes:
            print(ligne)
        if args.verifier:
            continue
        for relatif in sorted(fichiers_partages(source)):
            destination = cible / relatif
            if destination.exists() and filecmp.cmp(source / relatif, destination, shallow=False):
                continue
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source / relatif, destination)
            print(f"copié     {args.depuis}/{relatif.as_posix()} -> {cible.name}")

    if args.verifier:
        print("OK : les 3 dossiers ont le même code." if total == 0
              else f"{total} différence(s) avec {args.depuis}.")
        return 1 if total else 0
    print("Synchronisation terminée (config.bat, README.md et guides non touchés).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
