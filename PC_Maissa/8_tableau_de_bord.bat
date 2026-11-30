@echo off
cd /d "%~dp0"
if not exist config.bat (
  echo [ERREUR] config.bat absent. Copie celui de ton PC, par exemple :
  echo          copy deploiement\PC_Ons\config.bat .
  pause
  exit /b 1
)
call config.bat

if not exist ".venv\Scripts\python.exe" (
  echo [ERREUR] Pas de venv. Lance d'abord 1_installer.bat
  pause
  exit /b 1
)

title Tableau de bord SmartFactory
echo === Tableau de bord : http://localhost:8080  (broker %MQTT_HOST%:%MQTT_PORT%) ===
".venv\Scripts\python.exe" scripts\dashboard.py --host %MQTT_HOST% --port %MQTT_PORT% --open
pause
