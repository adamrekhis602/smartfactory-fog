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

rem Ouvre le noeud, la machine et la surveillance dans 3 fenetres.
start "Noeud Fog %NODE_ID%" cmd /k 4_lancer_noeud.bat
start "Machine %NODE_ID%" cmd /k 5_lancer_machine.bat
start "Surveillance" cmd /k 6_surveiller.bat
