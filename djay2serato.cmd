@echo off
rem Run djay2serato from this folder. Dry run by default; add --apply to write.
cd /d "%~dp0"
py -c "import mutagen" 2>nul || py -m pip install --user --quiet -r requirements.txt
py -m djay2serato %*
if "%~1"=="" pause
