@echo off
rem Build AppNetCage.exe with PyInstaller (safe: never deletes dist/build)
pyinstaller --clean --noconfirm appnetcage.spec
echo.
if exist dist\AppNetCage.exe echo OK: dist\AppNetCage.exe
