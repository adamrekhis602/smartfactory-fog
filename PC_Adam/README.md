# PC de Adam : machine A + noeud Fog A

Ce dossier contient **tout le code qui tourne sur le PC de Adam**. Le code est identique dans les
3 dossiers ; seul `config.bat` change :

| Réglage | Valeur |
|---|---|
| NODE_ID | `A` |
| PEERS | `B,C` |
| MQTT_HOST | `localhost (le broker tourne sur ce PC)` |
| Broker MQTT sur ce PC | oui |

Guide complet pas à pas : [`Guide_PC_Adam.pdf`](Guide_PC_Adam.pdf).

**Avant tout (PC d'Adam seulement)**

1. `0_ouvrir_pare_feu.bat` : clic droit > Exécuter en tant qu'administrateur (une seule fois).
2. Arrêter le service Windows Mosquitto (une fois, PowerShell admin) :
   `net stop mosquitto` puis `sc.exe config mosquitto start= disabled`.
3. `0_lancer_broker.bat` : le broker MQTT partagé (laisser ouvert).

**Mise en route (Windows, Python 3.10+)**

    .\1_installer.bat        # crée le venv .venv et installe paho-mqtt + pytest
    .\2_tester.bat           # 93 passed, 2 skipped
    .\3_verifier_broker.bat  # [OK] réseau, [OK] MQTT
    .\4_lancer_noeud.bat     # terminal 1 : noeud Fog A
    .\5_lancer_machine.bat   # terminal 2 : machine A
    .\8_tableau_de_bord.bat  # optionnel : http://localhost:8080
