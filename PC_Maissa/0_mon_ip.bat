@echo off
echo Adresses IPv4 de ce PC (prendre celle du Wi-Fi / Ethernet partage) :
ipconfig | findstr /i "IPv4"
pause
