@echo off
rem Build the single-file portable exe (no install, run from anywhere).
rem Requires: pip install pyinstaller pillow
cd /d "%~dp0"
python -m PyInstaller --noconfirm --clean --onefile --windowed ^
  --name ImgAutoName-portable --icon assets\icon.ico ^
  --add-data "assets\icon.png;assets" --add-data "VERSION;." app.py
echo.
echo Built: dist\ImgAutoName-portable.exe
pause
