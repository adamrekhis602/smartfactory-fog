@echo off
rem A lancer UNE fois, clic droit > Executer en tant qu'administrateur.
net session >nul 2>nul
if errorlevel 1 (
  echo [ERREUR] Clic droit sur ce fichier > "Executer en tant qu'administrateur".
  pause
  exit /b 1
)
netsh advfirewall firewall delete rule name="SmartFactory MQTT 1883" >nul 2>nul
netsh advfirewall firewall add rule name="SmartFactory MQTT 1883" dir=in action=allow protocol=TCP localport=1883
echo [OK] Port 1883 ouvert pour les PC de Maissa et Ons.
pause
