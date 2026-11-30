# SmartFactory Fog : 3 machines, 3 PC, 3 noeuds Fog

Projet DevOps / Fog computing. Une ligne de **3 machines identiques** (A, B, C) doit produire
**120 pièces/min** (40 chacune). Chaque machine est pilotée par un **noeud Fog** (Python, MQTT).
Les noeuds protègent l'opérateur localement, élisent un chef (arbitre seulement), se partagent la
charge quand une machine faiblit, et reprennent la machine d'un noeud mort.

Le projet a été **déployé et testé sur 3 PC réels**, dans 3 lieux différents :

| Dossier | PC | Machine / noeud | Rôle en plus |
|---|---|---|---|
| [`PC_Adam/`](PC_Adam/) | PC d'Adam | A | **broker MQTT** (Mosquitto) partagé |
| [`PC_Maissa/`](PC_Maissa/) | PC de Maissa | B | — |
| [`PC_Ons/`](PC_Ons/) | PC d'Ons | C | — |

**Chaque dossier contient tout ce qui tourne sur un PC** : le code (noeud Fog, machine simulée,
tests, scripts), sa configuration `config.bat`, les lanceurs `.bat` et son guide PDF. Le code est
le même dans les 3 dossiers ; seul `config.bat` change (identifiant de la machine, voisins, adresse
du broker). Chaque PC crée son propre environnement virtuel `.venv` (non versionné).

## Comment les 3 PC communiquent

```
PC Maissa (B)                PC Adam (A + broker)               PC Ons (C)
machine B ─┐                 ┌───────────────────┐               ┌─ machine C
           ├── MQTT/TCP ───► │  broker Mosquitto │ ◄── MQTT/TCP ─┤
noeud B  ──┘   via Tailscale │      :1883        │  via Tailscale└── noeud C
                             └───────────────────┘
                              machine A + noeud A
```

- **Réseau** : Tailscale relie les 3 PC dans un réseau privé (adresses `100.x.x.x`), même à distance.
  Le broker est joint à l'adresse Tailscale d'Adam, port 1883.
- **MQTT** : personne ne parle directement ; chacun publie sur des sujets et s'abonne à ceux qui
  l'intéressent.

| Sujet | De → vers | Rôle |
|---|---|---|
| `usine/X/vibration`, `temperature`, `energy`, `presence` | machine → noeud | mesures |
| `fog/X/actuators` (chaque seconde) | noeud → machine | cadence à suivre ; sans ordre pendant 5 s, la machine passe seule à 15 (sécurité) |
| `fog/heartbeat/X` (toutes les 2 s) | noeud → tous | « je suis vivant » ; message de décès (LWT) si la connexion tombe |
| `fog/line/plan` | chef → tous | répartition de la charge |
| `fog/offload/request`, `offer`, `award` | noeuds | négociation d'aide |
| `usine/X/cmd` | tableau de bord → machine | panne, réparer, défaut |

- **Vie / mort sans horloge commune** : un pair est vivant si son battement est **arrivé** il y a
  moins de 6 s, mesuré avec l'horloge locale monotone. L'heure écrite par un autre PC n'est jamais
  utilisée (testé avec ±5 min de décalage).
- **Chef** = plus petit id vivant ; il arbitre seulement, la sécurité reste locale.
- **Adoption** : si un noeud meurt, le suivant dans l'anneau A→B→C→A pilote sa machine.

## Démarrage le jour J

1. **Adam** : `0_lancer_broker.bat`, puis `4_lancer_noeud.bat`, `5_lancer_machine.bat`.
2. **Maissa et Ons** : vérifier Tailscale (Connected), puis `4_lancer_noeud.bat`, `5_lancer_machine.bat`.
3. N'importe qui : `8_tableau_de_bord.bat` (http://localhost:8080).

Le détail de l'installation (Python, venv, Tailscale, pare-feu, dépannage) est dans le guide PDF de
chaque dossier.

## Scénarios vérifiés sur les 3 PC

| Scénario | Résultat |
|---|---|
| Ligne normale | 120 pièces/min (40 + 40 + 40), chef A |
| Panne de la machine B | A et C montent à 54 : **108** (80 sans collaboration) |
| Réparation de B | retour à 120 |
| Opérateur près de B | B ralentit tout de suite ; 120 avec collaboration (95 sans) |
| Noeud A arrêté | B devient chef et adopte la machine A : toujours 120 ; A relancé reprend sa machine |

## Tableau de bord

`8_tableau_de_bord.bat` ouvre une page web : production de la ligne, chef, messages MQTT/s, état de
chaque machine, journal de la négociation, et boutons Panne / Réparer / Défaut / Opérateur. C'est un
simple client MQTT en plus, sans changement dans les noeuds.

![Tableau de bord](docs/tableau_de_bord.png)

## Tests

Dans n'importe quel dossier PC (après `1_installer.bat`) : `2_tester.bat` → 76 passed, 2 skipped.
Avec le broker lancé (PC d'Adam) : `$env:MQTT_TEST_HOST = "localhost"` puis
`.\.venv\Scripts\python.exe -m pytest -q tests` → 78 passed.

## État du projet

- [x] Coeur logique en fonctions pures testables (`fog-node/rules, predictor, plan, election`)
- [x] Exécution des noeuds (MQTT, boucle) + simulateur de machine
- [x] Déploiement réel sur 3 PC reliés par Tailscale, broker partagé, horloges non synchronisées
- [x] Tableau de bord web
- [ ] Remarque 1 : bon de travail + compteur de pièces dans le battement (en attente de précision)
- [ ] Remarque 3 : publier sur changement, profils `legacy` / `economy`, mesure des messages/s
- [ ] Cloud-api, buffer offline, comparatif Fog/Cloud ; docker-compose, Prometheus, Grafana, CI/CD

## Détails techniques (lancement manuel, sans les .bat)

Les commandes ci-dessous se lancent depuis un dossier `PC_xxx`.

### Changements par rapport au dossier initial

| Problème du dossier | Correction |
|---|---|
| Oscillation ATTENTION <-> NORMAL (réduire la charge fait remonter le temps restant) | Hystérésis : entrée sous 60 s, sortie au-delà de 120 s (`rules.update_warning`) |
| L'état `retained` d'un nœud mort reste sur le broker | `DEAD` si le propriétaire de l'état n'est plus vivant ou si aucun état n'a été reçu (`plan.effective_states`) |
| Si fog-a meurt, le poste A n'a plus de nœud de sécurité | Adoption : le suivant vivant dans l'anneau reprend le poste (`election.station_owner`) |

### Lancer les tests

    pip install pytest
    pytest -q tests
    # sans pytest : python3 scripts/run_tests_nopytest.py

### Lancer trois noeuds Fog avec MQTT (PowerShell)

Installer les dependances Python :

    py -m pip install -r requirements.txt

Le lanceur ouvre un terminal distinct pour chaque noeud, machine et le watcher. `MQTT_HOST`, `MQTT_PORT` et
`MQTT_KEEPALIVE` sont transmis aux clients (valeurs par defaut : `localhost`, `1883` et `5`). Pour le deploiement
sur trois PC, configurez l'adresse IP du broker partagee sur chaque PC, par exemple :

    $env:MQTT_HOST = "192.168.1.10"
    $env:MQTT_PORT = "1883"
    $env:MQTT_KEEPALIVE = "5"

Le lanceur utilise un broker deja lance par defaut :

    .\scripts\run_all.ps1

Pour demarrer aussi le broker dans son propre terminal Docker ou Mosquitto natif :

    .\scripts\run_all.ps1 -Broker docker
    .\scripts\run_all.ps1 -Broker native

Pour lancer seulement le watcher MQTT :

    py .\scripts\watch.py --host 192.168.1.10 --port 1883

Dans un premier terminal, lancer Mosquitto avec Docker :

    $config = (Resolve-Path .\mosquitto\mosquitto.conf).Path.Replace('\', '/')
    docker run --rm --name smartfactory-mosquitto -p 1883:1883 -v "${config}:/mosquitto/config/mosquitto.conf:ro" eclipse-mosquitto:2

Sans Docker, installer Mosquitto pour Windows depuis https://mosquitto.org/download/ puis lancer :

    mosquitto.exe -c .\mosquitto\mosquitto.conf -v

Dans trois autres terminaux, depuis la racine du depot :

Terminal A :

    $env:NODE_ID = "A"
    $env:PEERS = "B,C"
    $env:MQTT_HOST = "192.168.1.10"
    python .\fog-node\main.py

Terminal B :

    $env:NODE_ID = "B"
    $env:PEERS = "A,C"
    $env:MQTT_HOST = "192.168.1.10"
    python .\fog-node\main.py

Terminal C :

    $env:NODE_ID = "C"
    $env:PEERS = "A,B"
    $env:MQTT_HOST = "192.168.1.10"
    python .\fog-node\main.py

Dans trois autres terminaux, lancer les machines Edge independantes :

Machine A :

    $env:NODE_ID = "A"
    $env:MQTT_HOST = "192.168.1.10"
    python .\machine-sim\main.py

Machine B :

    $env:NODE_ID = "B"
    $env:MQTT_HOST = "192.168.1.10"
    python .\machine-sim\main.py

Machine C :

    $env:NODE_ID = "C"
    $env:MQTT_HOST = "192.168.1.10"
    python .\machine-sim\main.py

Injecter des evenements depuis la racine du depot :

    python .\scripts\inject.py --host 192.168.1.10 --port 1883 presence B on

La commande republie la presence toutes les 2 s ; `Ctrl+C` envoie automatiquement `off`.

    python .\scripts\inject.py presence B off
    python .\scripts\inject.py defaut B
    python .\scripts\inject.py panne B
    python .\scripts\inject.py reparer B

Lancer le journal des evenements avec la meme adresse :

    python .\scripts\event_log.py --host 192.168.1.10 --port 1883

Les noeuds utilisent `COLLABORATION=on` par defaut. Pour comparer le mode autonome, definir
`$env:COLLABORATION = "off"` avant de lancer le processus.

Pour lancer les tests d'integration contre un broker actif :

    $env:MQTT_TEST_HOST = "localhost"
    $env:MQTT_TEST_PORT = "1883"
    python -m pytest -v .\tests\test_mqtt_integration.py
