@echo off
cd /d "%~dp0"
if not exist config.bat (
  echo [ERREUR] config.bat absent. Copie celui de ton PC, par exemple :
  echo          copy deploiement\PC_Ons\config.bat .
  pause
  exit /b 1
)
call config.bat

echo === Installation (une seule fois) : PC de %NODE_ID% ===
where python >nul 2>nul
if errorlevel 1 (
  echo [ERREUR] python introuvable. Installe Python 3.12 depuis python.org
  echo          et coche "Add python.exe to PATH".
  pause
  exit /b 1
)
python -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)"
if errorlevel 1 (
  echo [ERREUR] Python 3.10 minimum. Version actuelle :
  python --version
  pause
  exit /b 1
)
python --version
if not exist ".venv\Scripts\python.exe" (
  echo Creation du venv .venv ...
  python -m venv .venv
  if errorlevel 1 ( echo [ERREUR] creation du venv impossible & pause & exit /b 1 )
)
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements-dev.txt
if errorlevel 1 ( echo [ERREUR] installation des paquets & pause & exit /b 1 )
echo.
echo [OK] Installation terminee. Etape suivante : 2_tester.bat
pause
