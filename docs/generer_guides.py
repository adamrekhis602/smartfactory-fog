"""Génère les guides PDF des 3 PC (Guide_PC_Adam.pdf, Guide_PC_Maissa.pdf, Guide_PC_Ons.pdf).

Un seul modèle HTML, 3 versions. Le PDF est produit par Microsoft Edge en mode sans fenêtre
(présent sur tout Windows). Après une modification du projet, mettre à jour ce fichier puis :

    python docs\\generer_guides.py
"""

from __future__ import annotations

import html
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BROKER_IP = "100.93.163.16"
TESTS = "93 passed, 2 skipped"
TESTS_BROKER = "95 passed"

PCS = {
    "Adam": {"id": "A", "peers": "B,C", "host": "localhost (le broker est sur ton PC)",
             "role": "la machine A et son noeud Fog A, et aussi le broker MQTT partagé par les 3 PC"},
    "Maissa": {"id": "B", "peers": "A,C", "host": f"l'IP du PC d'Adam (ex. {BROKER_IP})",
               "role": "la machine B et son noeud Fog B. Le broker MQTT est sur le PC d'Adam"},
    "Ons": {"id": "C", "peers": "A,B", "host": f"l'IP du PC d'Adam (ex. {BROKER_IP})",
            "role": "la machine C et son noeud Fog C. Le broker MQTT est sur le PC d'Adam"},
}

CSS = """
@page { size: A4; margin: 16mm 15mm; }
body { font-family: "Segoe UI", Arial, sans-serif; font-size: 10.3pt; color: #1c2430; line-height: 1.42; }
h1 { font-size: 20pt; margin: 0 0 4px; color: #1d4e89; }
h2 { font-size: 13.5pt; color: #1d4e89; border-bottom: 2px solid #e3e7ec; padding-bottom: 3px;
     margin: 18px 0 8px; break-after: avoid; }
h3 { font-size: 11pt; margin: 12px 0 4px; break-after: avoid; }
p { margin: 5px 0; }
ul { margin: 4px 0 6px 0; padding-left: 18px; } li { margin: 2px 0; }
table { width: 100%; border-collapse: collapse; margin: 6px 0 8px; font-size: 9.6pt; break-inside: avoid; }
th { background: #e8eff8; text-align: left; } th, td { border: 1px solid #d5dbe3; padding: 4px 6px; vertical-align: top; }
code, pre { font-family: Consolas, monospace; font-size: 9.2pt; }
pre { background: #f4f6f8; border: 1px solid #e3e7ec; border-radius: 6px; padding: 6px 9px; margin: 5px 0;
      white-space: pre-wrap; break-inside: avoid; }
.lead { color: #475467; font-size: 11pt; }
.new { background: #e7f5ec; border-left: 4px solid #1f8a4c; padding: 6px 10px; margin: 8px 0; break-inside: avoid; }
.warn { background: #fff3de; border-left: 4px solid #b26a00; padding: 6px 10px; margin: 8px 0; break-inside: avoid; }
.me { font-weight: 700; background: #fff3de; }
img { width: 100%; border: 1px solid #d5dbe3; border-radius: 6px; margin: 6px 0; }
.small { font-size: 9pt; color: #667085; }
"""


def e(text: str) -> str:
    return html.escape(text, quote=False)


def guide(name: str) -> str:
    pc = PCS[name]
    me = pc["id"]
    rows = "".join(
        f'<tr class="{"me" if n == name else ""}"><td>{n}{" (toi)" if n == name else ""}</td>'
        f'<td>{p["id"]}</td><td>{p["peers"]}</td>'
        f'<td>{"Broker Mosquitto" if n == "Adam" else "—"}</td>'
        f'<td>{"localhost" if n == "Adam" else "IP du PC d&#39;Adam"}</td></tr>'
        for n, p in PCS.items()
    )
    adam_broker = """
<h3>Spécial Adam : le broker</h3>
<ul>
<li>Installer Mosquitto pour Windows (64 bits) : https://mosquitto.org/download/ (options par défaut).</li>
<li>Clic droit sur <code>0_ouvrir_pare_feu.bat</code> &gt; Exécuter en tant qu'administrateur : ouvre le port
1883 pour Maissa et Ons.</li>
<li>Donner ton adresse à Maissa et Ons : à distance, l'adresse Tailscale (section 2 bis) ; sur le même Wi-Fi,
l'adresse IPv4 affichée par <code>0_mon_ip.bat</code>.</li>
</ul>
<p>Le service Windows de Mosquitto 2 n'écoute que localhost : les autres PC ne pourraient pas se connecter.
<code>0_lancer_broker.bat</code> arrête ce service et relance Mosquitto avec <code>mosquitto\\mosquitto.conf</code>
(port 1883 ouvert à tout le réseau). Si « net stop » est refusé, lancer le .bat en administrateur une fois.</p>
""" if name == "Adam" else f"""
<h3>Régler l'adresse du broker</h3>
<p>Ouvrir <code>config.bat</code> avec le Bloc-notes (clic droit &gt; Modifier) et remplacer l'IP par celle donnée
par Adam :</p>
<pre>set "MQTT_HOST={BROKER_IP}"</pre>
<p>Ne touche pas NODE_ID, PEERS ni ORDER_PER_MACHINE. Si l'IP d'Adam change, refaire cette étape.</p>
"""
    adam_tests = f"""
<p>Adam, broker lancé, tu peux aussi lancer les tests d'intégration MQTT réels (PowerShell) :</p>
<pre>$env:MQTT_TEST_HOST = "localhost"
.\\.venv\\Scripts\\python.exe -m pytest -q tests</pre>
<p>Attendu : {TESTS_BROKER}.</p>
""" if name == "Adam" else ""
    shot = ROOT / "docs" / "tableau_de_bord.png"
    image = f'<img src="{shot.as_uri()}" alt="Tableau de bord">' if shot.exists() else ""

    return f"""<!DOCTYPE html><html lang="fr"><head><meta charset="utf-8">
<title>SmartFactory Fog - Guide PC {name}</title><style>{CSS}</style></head><body>
<h1>SmartFactory Fog — Guide du PC de {name}</h1>
<p class="lead">Tu fais tourner {e(pc["role"])}. Ce guide suit l'ordre réel : installer, tester, lancer,
démontrer, dépanner.</p>
<table><tr><th>PC</th><th>Machine / NODE_ID</th><th>PEERS</th><th>Rôle en plus</th><th>MQTT_HOST</th></tr>
{rows}</table>
<p>Ton dossier : <b>PC_{name}</b>. Le code est identique sur les 3 PC ; seul <code>config.bat</code> change
(NODE_ID={me}, PEERS={pc["peers"]}, MQTT_HOST = {e(pc["host"])}).</p>

<div class="new"><b>Nouveau dans cette version :</b> ordre de fabrication avec compteur de pièces par machine,
redistribution automatique des pièces d'une machine en panne, tableau de bord enrichi (bloc « Ordre de
fabrication », bouton « Nouvelle commande », explications des indicateurs), correctif de la négociation d'aide.
Tests : {TESTS}.</div>

<h2>1. Comment les 3 PC communiquent</h2>
<table><tr><th>PC Adam</th><th>PC Maissa</th><th>PC Ons</th></tr>
<tr><td>noeud Fog A + machine A<br><b>+ broker Mosquitto :1883</b></td><td>noeud Fog B + machine B<br>client MQTT</td>
<td>noeud Fog C + machine C<br>client MQTT</td></tr></table>
<ul>
<li><b>MQTT</b> : personne ne parle directement à personne. Chacun publie des messages sur des « sujets » et
s'abonne à ceux qui l'intéressent. Le broker (Mosquitto, sur le PC d'Adam) distribue. Les 3 PC le joignent par
son adresse IP (Tailscale), port TCP 1883.</li>
<li><b>Machine (Edge)</b> : <code>machine-sim</code> simule la machine : vibration, température, énergie,
présence opérateur, et <b>compte les pièces produites</b>. Elle exécute la cadence et le quota reçus sur
<code>fog/X/actuators</code>. Sans ordre pendant 5 s, elle se met seule en vitesse sûre (15 pièces/min).</li>
<li><b>Noeud Fog</b> : <code>fog-node</code> décide pour sa machine : sécurité opérateur, état (NORMAL 54,
ATTENTION 27, RALENTI 15, PANNE 0 pièces/min), prédiction de panne (vibration).</li>
<li><b>Battement de coeur</b> : chaque noeud publie <code>fog/heartbeat/X</code> toutes les 2 s. Un pair est
vivant si son dernier battement est arrivé il y a moins de 6 s, mesuré avec l'horloge locale de chaque PC.
L'heure écrite par un autre PC n'est jamais utilisée. Le testament MQTT (LWT) annonce la mort d'un noeud dès
que sa connexion tombe.</li>
<li><b>Chef</b> = plus petit id de <b>noeud</b> vivant (A, sinon B, sinon C). Il arbitre seulement : plan de
charge, attribution de l'aide, quotas de pièces. Il ne décide jamais de la sécurité. Une <b>machine</b> en panne
ne change pas le chef : seul l'arrêt du <b>noeud</b> (l'ordinateur) déclenche une élection.</li>
<li><b>Partage de charge</b> : objectif 120 pièces/min (40 par machine). Si une machine ralentit, son noeud
demande de l'aide (<code>fog/offload/request</code>), les autres font une offre selon leur marge privée
(14 pièces à température normale : 40 vers 54), le chef attribue (<code>fog/offload/award</code>).</li>
<li><b>Adoption</b> : si un noeud meurt mais que sa machine marche, le suivant dans l'anneau A→B→C→A reprend sa
machine. Avec COLLABORATION=off, ni aide, ni adoption, ni redistribution des pièces.</li>
<li><b>Sécurité locale d'abord</b> : la présence d'un opérateur plafonne la machine tout de suite, sans attendre
le réseau ni le chef.</li>
</ul>
<table><tr><th>Sujet MQTT</th><th>De → vers</th><th>Rôle</th></tr>
<tr><td><code>usine/X/vibration, temperature, energy, presence</code></td><td>machine → noeud</td><td>mesures</td></tr>
<tr><td><code>usine/X/production</code> (retenu)</td><td>machine → tous</td><td>compteur de pièces faites</td></tr>
<tr><td><code>fog/X/actuators</code></td><td>noeud → machine</td><td>cadence + quota de pièces</td></tr>
<tr><td><code>fog/heartbeat/X</code></td><td>noeud → tous</td><td>« je suis vivant » (toutes les 2 s)</td></tr>
<tr><td><code>fog/line/plan</code></td><td>chef → tous</td><td>répartition de la cadence</td></tr>
<tr><td><code>fog/line/order</code> (retenu)</td><td>chef ou tableau de bord → tous</td><td>commande en cours</td></tr>
<tr><td><code>fog/line/quotas</code> (retenu)</td><td>chef → tous</td><td>quota de pièces de chaque machine</td></tr>
<tr><td><code>fog/offload/request, offer, award</code></td><td>noeuds</td><td>négociation d'aide</td></tr>
<tr><td><code>usine/X/cmd</code></td><td>tableau de bord → machine</td><td>panne, réparer, défaut</td></tr></table>

<h2>2. Ordre de fabrication (compteur de pièces)</h2>
<ul>
<li>La ligne travaille sur une <b>commande</b> : par défaut 300 pièces (<code>ORDER_PER_MACHINE=100</code> dans
<code>config.bat</code>, <b>même valeur sur les 3 PC</b>), soit 100 par machine au départ.</li>
<li><b>Chaque machine compte ses pièces</b> (à 40 pièces/min : une pièce toutes les 1,5 s) et publie son
compteur. Le dernier compteur reste sur le broker : une machine relancée reprend là où elle en était.</li>
<li><b>Quota = pièces déjà faites + part de ce qui reste.</b> Si une machine s'arrête (panne ou machine hors
ligne), le chef redistribue son reste aux autres, au prorata de leur cadence. Exemple : 40 chacune, B tombe
en panne après 20 pièces → A +10, C +10. B réparée reprend une part du reste.</li>
<li><b>Noeud mort, machine qui tourne</b> : rien n'est redistribué ; le voisin pilote la machine.</li>
<li>Une machine qui atteint son quota s'arrête (cadence 0). Si une autre est en retard, le chef rééquilibre.
Quand le total est atteint, la commande est terminée.</li>
<li><b>Nouvelle commande</b> : bouton du tableau de bord (quantité au choix). Au démarrage, s'il n'y a aucune
commande sur le broker, le chef en crée une. Une commande terminée reste affichée jusqu'à la suivante.</li>
</ul>

<h2>3. Avant de commencer (une seule fois)</h2>
<ul>
<li>Python 3.12 (3.10 minimum) depuis python.org, en cochant « Add python.exe to PATH ». Vérifier :
<code>python --version</code>. Si le Microsoft Store s'ouvre : Paramètres &gt; Applications &gt; Alias
d'exécution &gt; désactiver « python.exe » et « python3.exe ».</li>
<li>Dans Windows, le réseau doit être en profil Privé.</li>
<li>Récupérer le code depuis GitHub, dans un chemin simple sans accents ni espaces :</li>
</ul>
<pre>git clone https://github.com/adamrekhis602/smartfactory-fog.git C:\\SmartFactory\\smartfactory-fog
cd C:\\SmartFactory\\smartfactory-fog\\PC_{name}</pre>
<p>Plus tard, pour récupérer les mises à jour : <code>git pull</code> dans <code>C:\\SmartFactory\\smartfactory-fog</code>.</p>
{adam_broker}
<h3>Travailler à distance avec Tailscale</h3>
<ul>
<li>Tailscale crée un réseau privé entre les 3 PC : chacun reçoit une adresse 100.x.x.x.</li>
<li>Adam crée le réseau (compte gratuit) et invite Maissa et Ons (console Tailscale &gt; Users &gt; Invite).
Chacun installe Tailscale (tailscale.com/download) et se connecte : l'icône doit dire Connected.</li>
<li>Adam lit son adresse : <code>&amp; "C:\\Program Files\\Tailscale\\tailscale.exe" ip -4</code> (chez nous :
{BROKER_IP}). C'est cette adresse qui va dans MQTT_HOST chez Maissa et Ons.</li>
<li>Test depuis Maissa ou Ons : <code>Test-NetConnection {BROKER_IP} -Port 1883</code> doit donner
<code>TcpTestSucceeded : True</code>.</li>
</ul>

<h2>4. Installer le venv et les paquets</h2>
<p>Le venv est un Python privé au dossier (<code>.venv</code>). Tous les .bat utilisent directement
<code>.venv\\Scripts\\python.exe</code> : pas besoin de l'« activer ». Double-cliquer sur
<code>1_installer.bat</code>. Équivalent à la main :</p>
<pre>cd C:\\SmartFactory\\smartfactory-fog\\PC_{name}
python -m venv .venv
.\\.venv\\Scripts\\python.exe -m pip install --upgrade pip
.\\.venv\\Scripts\\python.exe -m pip install -r requirements-dev.txt</pre>
<p>Paquets installés : paho-mqtt 2.x (MQTT) et pytest (tests). C'est tout.</p>

<h2>5. Vérifier avant de lancer</h2>
<table><tr><th>Fichier</th><th>Ce qu'il fait</th><th>Résultat attendu</th></tr>
<tr><td><code>2_tester.bat</code></td><td>Tests automatiques de la logique (sans réseau).</td>
<td>{TESTS} (les 2 sautés demandent un broker).</td></tr>
<tr><td><code>3_verifier_broker.bat</code></td><td>Teste la connexion TCP puis MQTT vers MQTT_HOST:1883 et liste
ce qui est déjà en ligne.</td><td>1) [OK] 2) [OK] 3) noeuds/machines vus.</td></tr></table>
{adam_tests}
<h2>6. Le jour J : ordre de lancement</h2>
<table><tr><th>#</th><th>Qui</th><th>Action</th></tr>
<tr><td>1</td><td>Adam</td><td><code>0_lancer_broker.bat</code> (laisser la fenêtre ouverte).</td></tr>
<tr><td>2</td><td>Maissa, Ons</td><td><code>3_verifier_broker.bat</code> : doit dire [OK] [OK].</td></tr>
<tr><td>3</td><td>Les 3</td><td><code>lancer_tout.bat</code> : ouvre 3 fenêtres (noeud, machine, surveillance). On peut
aussi lancer <code>4_lancer_noeud.bat</code> et <code>5_lancer_machine.bat</code> séparément.</td></tr>
<tr><td>4</td><td>Les 3</td><td>Attendre ~10 s. Le noeud doit afficher les lignes ci-dessous.</td></tr>
<tr><td>5</td><td>Un des 3</td><td><code>8_tableau_de_bord.bat</code>, puis <b>Nouvelle commande</b> si besoin.</td></tr></table>
<pre>INFO [node={me}] node joined peer=...
INFO [node={me}] order quotas id=CMD-... A=0/100 B=0/100 C=0/100
INFO [node={me}] status leader=A my_stations={me} line_rate=120.0 order=12/300 (...)
INFO [node={me}] actuator received rate=40.0 limit=100      (fenêtre machine)</pre>
<p><code>line_rate=120.0</code> = la ligne produit 120 pièces/min ; <code>order=12/300</code> = pièces faites
sur la commande. Le chef est A tant que le noeud A vit. Les 4 premières secondes, le noeud ne s'occupe que de
sa machine (période de grâce).</p>
<table><tr><th>Fichier</th><th>Rôle</th></tr>
<tr><td><code>4_lancer_noeud.bat</code></td><td>Noeud Fog {me} (décisions, sécurité, collaboration).</td></tr>
<tr><td><code>5_lancer_machine.bat</code></td><td>Machine simulée {me} (compte ses pièces).</td></tr>
<tr><td><code>6_surveiller.bat</code></td><td>Affiche tout le trafic MQTT.</td></tr>
<tr><td><code>7_journal.bat</code></td><td>Journal des événements importants.</td></tr>
<tr><td><code>8_tableau_de_bord.bat</code></td><td>Page web http://localhost:8080 (voir section 7).</td></tr>
<tr><td><code>injecter.bat</code></td><td>Provoquer un événement (présence, panne, réparation).</td></tr>
<tr><td><code>config.bat</code></td><td>Tes réglages (lu par tous les autres .bat).</td></tr></table>
<div class="warn">Arrêter : Ctrl+C dans chaque fenêtre. Adam arrête le broker en dernier. Si le PC d'Adam
s'éteint, le broker disparaît et tout s'arrête (point unique, limite connue à citer à l'oral). Les machines
passent alors seules en vitesse sûre après 5 s.</div>

<h2>7. Le tableau de bord</h2>
{image}
<ul>
<li><b>Production de la ligne</b> : pièces/min produites maintenant (objectif 120).</li>
<li><b>Sans collaboration</b> : ce que la ligne ferait si chaque machine travaillait seule (40 max).</li>
<li><b>Pièces sauvées / min</b> : gain grâce à l'entraide = production − sans collaboration.</li>
<li><b>Chef (arbitre)</b> : le noeud élu (l'ordinateur), pas la machine.</li>
<li><b>Ordre de fabrication</b> : pièces faites / total, reste, durée, pièces reprises par d'autres machines,
bouton <b>Nouvelle commande</b>.</li>
<li><b>Cartes machines</b> : « Machine X » (état, en ligne) et « Noeud X » (vivant, chef) séparés ; cadence ;
pièces « faites / quota » ; boutons Panne, Réparer, Défaut, Opérateur.</li>
<li><b>Journal</b> : négociation d'aide, redistributions (« B arrêtée à 20 pièces : A +10, C +10 »),
changements de chef avec leur raison.</li>
</ul>

<h2>8. Scénarios de démonstration</h2>
<p>Depuis le tableau de bord (boutons) ou depuis n'importe quel PC avec <code>injecter.bat</code>.</p>
<table><tr><th>Scénario</th><th>Action</th><th>Résultat attendu</th></tr>
<tr><td>Ligne normale</td><td>—</td><td>120 (40 + 40 + 40), compteurs qui montent.</td></tr>
<tr><td>Opérateur près de B</td><td>Bouton Opérateur, ou <code>injecter.bat presence B on</code></td>
<td>B plafonné tout de suite ; A et C compensent : 120 au lieu de 95.</td></tr>
<tr><td>Panne de la machine B</td><td>Bouton Panne, ou <code>injecter.bat panne B</code></td>
<td>A et C à 54 : 108 au lieu de 80 (+28). Le reste de B est redistribué à A et C. Le chef ne change pas.</td></tr>
<tr><td>Réparation</td><td>Bouton Réparer, ou <code>injecter.bat reparer B</code></td>
<td>Retour à 120 ; B reprend une part du reste.</td></tr>
<tr><td>Défaut progressif</td><td>Bouton Défaut, ou <code>injecter.bat defaut C</code></td>
<td>Vibration qui monte, C passe en ATTENTION avant la panne, l'aide est négociée.</td></tr>
<tr><td>Mort d'un noeud</td><td>Fermer la fenêtre « Noeud Fog A »</td>
<td>« Nouveau chef : noeud B » ; B pilote la machine A : toujours 120, aucun quota ne change. A relancé
redevient chef et reprend sa machine.</td></tr>
<tr><td>Fin de commande</td><td>Attendre</td><td>« Commande terminée en X s », cadences à 0.</td></tr>
<tr><td>Sans collaboration</td><td><code>COLLABORATION=off</code> dans les 3 config.bat, relancer les noeuds</td>
<td>Chacun seul : pas d'aide, pas d'adoption ; les pièces d'une machine en panne ne sont faites par personne.</td></tr>
</table>

<h2>9. Dépannage</h2>
<table><tr><th>Symptôme</th><th>Cause probable</th><th>Solution</th></tr>
<tr><td>« python introuvable » ou le Store s'ouvre</td><td>Python absent ou alias Windows</td>
<td>Installer Python 3.12 en cochant PATH ; désactiver les alias (section 3).</td></tr>
<tr><td>3_verifier_broker : [ECHEC] à l'étape 1</td><td>Mauvaise IP, broker éteint, pare-feu, Tailscale
déconnecté</td><td>Vérifier l'IP, broker lancé, pare-feu ouvert, Tailscale « Connected », profil réseau Privé.</td></tr>
<tr><td>Broker OK mais « Vus : rien »</td><td>Le service Windows Mosquitto tourne aussi : 2 brokers</td>
<td>PowerShell admin : <code>net stop mosquitto</code> puis <code>sc.exe config mosquitto start= disabled</code>.
Relancer <code>0_lancer_broker.bat</code> puis le noeud.</td></tr>
<tr><td>« duplicate node id »</td><td>Deux PC ont le même NODE_ID</td>
<td>Chacun garde son dossier PC_ ; ne pas lancer deux fois le même noeud.</td></tr>
<tr><td>Machine à 15 pièces/min</td><td>Plus d'ordre du noeud depuis 5 s</td>
<td>Le noeud est-il lancé et connecté ? C'est la sécurité voulue.</td></tr>
<tr><td>Cadences à 0, rien ne bouge</td><td>La commande est terminée</td>
<td>Tableau de bord : <b>Nouvelle commande</b>.</td></tr>
<tr><td>Quotas différents d'un PC à l'autre</td><td>ORDER_PER_MACHINE différent dans les config.bat</td>
<td>Mettre la même valeur sur les 3 PC.</td></tr>
<tr><td>« Pas de venv »</td><td>Installation non faite</td><td>Lancer <code>1_installer.bat</code>.</td></tr>
<tr><td>Tests qui échouent</td><td>Mauvaise version de Python ou code pas à jour</td>
<td><code>git pull</code> ; <code>python --version</code> (3.10+) ; supprimer .venv et relancer 1_installer.bat.</td></tr>
</table>

<h2>10. État du projet (à dire à l'oral)</h2>
<ul>
<li><b>Fait et testé</b> : sécurité locale, élection du chef, négociation d'aide, adoption, COLLABORATION on/off,
période de grâce, garde contre noeud en double, vie/mort sur l'heure d'arrivée locale (tests avec ±5 min de
décalage d'horloge), keepalive 5 s, MQTT_HOST/MQTT_PORT. Tests : {TESTS} ({TESTS_BROKER} avec broker).</li>
<li><b>Remarque 1</b> (bon de travail + compteur de pièces) : <b>faite</b>. Ordre de fabrication, compteur par
machine, redistribution du reste d'une machine arrêtée, tableau de bord.</li>
<li><b>Remarque 2</b> (3 PC, horloges non synchronisées) : couverte par le code et déployée sur 3 PC via
Tailscale.</li>
<li><b>Remarque 3</b> (moins de messages, profils legacy/economy) : pas encore codée.</li>
<li>Limite connue : le broker unique (PC d'Adam) est un point unique de défaillance.</li>
</ul>
<p class="small">Développeurs : le code doit rester identique dans les 3 dossiers PC.
Après une modification : <code>python synchroniser_pc.py --depuis PC_Ons</code> puis
<code>python synchroniser_pc.py --verifier</code>. Ce guide est généré par <code>docs\\generer_guides.py</code>.</p>
</body></html>"""


def find_edge() -> str:
    for path in (r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                 r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"):
        if Path(path).exists():
            return path
    found = shutil.which("msedge")
    if not found:
        sys.exit("Microsoft Edge introuvable : impossible de produire les PDF.")
    return found


def main() -> int:
    edge = find_edge()
    with tempfile.TemporaryDirectory() as tmp:
        for name in PCS:
            page = Path(tmp) / f"guide_{name}.html"
            page.write_text(guide(name), encoding="utf-8")
            out = ROOT / f"PC_{name}" / f"Guide_PC_{name}.pdf"
            subprocess.run(
                [edge, "--headless=new", "--disable-gpu", "--no-pdf-header-footer",
                 f"--user-data-dir={Path(tmp) / 'edge'}",
                 f"--print-to-pdf={out}", page.as_uri()],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120,
            )
            print(f"OK {out.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
