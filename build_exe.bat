@echo off
REM Builds "WaveSketch v1.0.exe" (one file, no console window) on Windows.
REM Needs Python 3.8+ from python.org with "Add python.exe to PATH" ticked.
cd /d "%~dp0"
python -m pip install --upgrade pyinstaller
python -m PyInstaller --onefile --windowed --name "WaveSketch v1.0" wavesketch_v1.0.py
echo.
echo Done. Your program is in the "dist" folder: dist\WaveSketch v1.0.exe
pause
