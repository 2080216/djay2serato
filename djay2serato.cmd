@echo off
rem djay2serato: drop music files or folders on this file to sync just those tracks,
rem or double-click it for the whole djay library. It always shows a dry run first and
rem asks before writing anything.
cd /d "%~dp0"
py -c "import mutagen" 2>nul || py -m pip install --user --quiet -r requirements.txt
py -m djay2serato --ask %*
echo.
pause
