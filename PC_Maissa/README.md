# PC de Maissa : machine B + noeud Fog B

Ce dossier contient **tout le code qui tourne sur le PC de Maissa**. Le code est identique dans les
3 dossiers ; seul `config.bat` change :

| Réglage | Valeur |
|---|---|
| NODE_ID | `B` |
| PEERS | `A,C` |
| MQTT_HOST | `100.93.163.16 (adresse Tailscale du PC d'Adam)` |
| Broker MQTT sur ce PC | non |

Guide complet pas à pas : [`Guide_PC_Maissa.pdf`](Guide_PC_Maissa.pdf).

**Mise en route (Windows, Python 3.10+)**

    .\1_installer.bat        # crée le venv .venv et installe paho-mqtt + pytest
    .\2_tester.bat           # 76 passed, 2 skipped
    .\3_verifier_broker.bat  # [OK] réseau, [OK] MQTT
    .\4_lancer_noeud.bat     # terminal 1 : noeud Fog B
    .\5_lancer_machine.bat   # terminal 2 : machine B
    .\8_tableau_de_bord.bat  # optionnel : http://localhost:8080
