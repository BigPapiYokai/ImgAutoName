@echo off
rem Build ImgAutoName-Setup-v1.1.0.exe (onedir PyInstaller app + Inno Setup).
rem Requires: pip install pyinstaller pillow  +  Inno Setup 6 (winget install JRSoftware.InnoSetup)
cd /d "%~dp0"
python -m PyInstaller --noconfirm --clean --onedir --windowed --name ImgAutoName --icon assets\icon.ico --add-data "assets\icon.png;assets" app.py
if errorlevel 1 goto :err
set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" set "ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" goto :noiscc
"%ISCC%" packaging\ImgAutoName.iss
if errorlevel 1 goto :err
echo.
echo Built: dist-installer\ImgAutoName-Setup-v1.1.0.exe
pause
goto :eof
:noiscc
echo Inno Setup (ISCC.exe) not found. Install it: winget install -e --id JRSoftware.InnoSetup
pause
goto :eof
:err
echo Build failed.
pause
