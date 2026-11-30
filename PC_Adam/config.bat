@echo off
rem ===== Configuration du PC de Adam (machine A) =====
rem Ce fichier est lu par tous les autres .bat. Ne change que MQTT_HOST si besoin.
set "NODE_ID=A"
set "PEERS=B,C"
rem Le broker tourne sur CE PC (Adam) : localhost suffit.
set "MQTT_HOST=localhost"
set "MQTT_PORT=1883"
set "MQTT_KEEPALIVE=5"
rem on = les noeuds collaborent ; off = chaque noeud seul (pour comparer)
set "COLLABORATION=on"
rem Ordre de fabrication : pieces par machine de la commande lancee au demarrage
rem (3 x 100 = 300 pieces). Meme valeur sur les 3 PC. Nouvelle commande : tableau de bord.
set "ORDER_PER_MACHINE=100"
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
