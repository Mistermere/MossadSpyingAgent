@echo off
rem Builds Tabwise.exe, Tracker.exe and StartTabwise.exe into the dist folder. Double-click to run.
cd /d "%~dp0"

py -m pip install --upgrade pyinstaller customtkinter pillow pywin32 psutil || goto failed

rem a running program cannot be replaced
taskkill /f /im Tabwise.exe >nul 2>&1
taskkill /f /im Tracker.exe >nul 2>&1

py -m PyInstaller --noconfirm --clean --onefile --windowed --icon icon.ico --name Tabwise --collect-all customtkinter --add-data "assets;assets" --add-data "voice;voice" --add-data "icon.ico;." dashboard.py || goto failed
py -m PyInstaller --noconfirm --clean --onefile --windowed --icon icon.ico --name Tracker tracker.py || goto failed
py -m PyInstaller --noconfirm --clean --onefile --windowed --icon icon.ico --name StartTabwise watchdog.py || goto failed

echo.
echo Done. Open dist\StartTabwise.exe
pause
exit /b 0

:failed
echo.
echo The build failed. The error is above.
pause
exit /b 1
