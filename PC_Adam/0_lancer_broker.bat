@echo off
cd /d "%~dp0"
title Broker Mosquitto
set "MOSQ=mosquitto.exe"
if exist "%ProgramFiles%\mosquitto\mosquitto.exe" set "MOSQ=%ProgramFiles%\mosquitto\mosquitto.exe"
if exist "%ProgramFiles(x86)%\mosquitto\mosquitto.exe" set "MOSQ=%ProgramFiles(x86)%\mosquitto\mosquitto.exe"
echo Arret du service Mosquitto Windows s'il tourne (il n'ecoute que localhost)...
net stop mosquitto >nul 2>nul
sc query mosquitto 2>nul | find "RUNNING" >nul
if not errorlevel 1 (
  echo [ERREUR] Le service Windows Mosquitto tourne encore : il y aurait 2 brokers.
  echo          Lance ce fichier en administrateur, ou une fois en admin :
  echo          net stop mosquitto  puis  sc.exe config mosquitto start= disabled
  pause
  exit /b 1
)
echo === Broker sur le port 1883, ouvert au reseau (laisser cette fenetre ouverte) ===
"%MOSQ%" -c "%~dp0mosquitto\mosquitto.conf" -v
if errorlevel 1 (
  echo [ERREUR] Mosquitto ne demarre pas. Installe-le : https://mosquitto.org/download/
  echo          ou le port 1883 est deja pris : net stop mosquitto (en admin^).
)
pause
