import os
import sys

# Le dossier s'appelle "fog-node" (tiret) : on l'ajoute au chemin d'import
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "fog-node"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "machine-sim"))
