@echo off
rem ===== Configuration du PC de Maissa (machine B) =====
rem Ce fichier est lu par tous les autres .bat. Ne change que MQTT_HOST si besoin.
set "NODE_ID=B"
set "PEERS=A,C"
rem >>> A MODIFIER : mettre l'adresse IP du PC d'Adam (Tailscale d Adam : 100.93.163.16)
set "MQTT_HOST=100.93.163.16"
set "MQTT_PORT=1883"
set "MQTT_KEEPALIVE=5"
rem on = les noeuds collaborent ; off = chaque noeud seul (pour comparer)
set "COLLABORATION=on"
rem Ordre de fabrication : pieces par machine de la commande lancee au demarrage
rem (3 x 100 = 300 pieces). Meme valeur sur les 3 PC. Nouvelle commande : tableau de bord.
set "ORDER_PER_MACHINE=100"
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
