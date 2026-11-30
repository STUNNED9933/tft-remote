@echo off
rem Local build of TFTRemote.exe (GitHub builds it automatically on every push).
rem Put TFTRemote.apk in this folder first if you want the phone app bundled in.
cd /d "%~dp0"
python -m pip install --upgrade pyinstaller mss numpy opencv-python-headless qrcode pillow || goto :fail
set APK=
if exist TFTRemote.apk set APK=--add-data "TFTRemote.apk;."
python -m PyInstaller --noconfirm --onefile --windowed --name TFTRemote --icon assets\icon.ico --add-data "phone.html;." --add-data "assets;assets" %APK% app.py || goto :fail
echo Done: %~dp0dist\TFTRemote.exe
pause
exit /b 0
:fail
echo Build failed.
pause
exit /b 1
