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

rem Exemples : injecter.bat presence B on   /   injecter.bat panne B   /   injecter.bat reparer B
if "%~1"=="" (
  echo Usage : injecter.bat presence^|defaut^|panne^|reparer A^|B^|C [on^|off]
  exit /b 1
)
".venv\Scripts\python.exe" scripts\inject.py --host %MQTT_HOST% --port %MQTT_PORT% %*
