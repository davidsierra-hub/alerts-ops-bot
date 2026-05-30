@echo off
cd /d "%~dp0"
echo ========================================
echo   Alerts_OPS - Reiniciando bot
echo ========================================
echo.

echo Cerrando procesos antiguos de bot.py...
powershell -Command "Get-CimInstance Win32_Process -Filter \"Name = 'python.exe'\" | Where-Object { $_.CommandLine -like '*bot.py*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force; Write-Host ('  Cerrado PID ' + $_.ProcessId) }"

echo.
echo Arrancando Alerts_OPS...
echo (Deja esta ventana abierta. Para detenerlo cierra la ventana o Ctrl+C.)
echo.
python bot.py
