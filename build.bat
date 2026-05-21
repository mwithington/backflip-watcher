@echo off
pip install pyinstaller watchdog httpx
pyinstaller --onefile --windowed --name backflip-watcher main.py
echo.
echo Done! Find backflip-watcher.exe in dist\
pause
