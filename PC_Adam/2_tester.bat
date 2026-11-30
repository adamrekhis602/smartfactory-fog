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

echo === Tests automatiques (sans reseau) ===
".venv\Scripts\python.exe" -m pytest -q tests
if errorlevel 1 ( echo [ECHEC] des tests echouent & pause & exit /b 1 )
echo [OK] Tous les tests passent.
pause
