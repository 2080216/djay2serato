@echo off
rem Opens the djay2serato window. Drop music files or folders on this file to open it
rem with just those tracks. Nothing is written until you press Write in the window.
cd /d "%~dp0"
where py >nul 2>nul || (
  echo Python is not installed. Get it from https://www.python.org/downloads/ and run this again.
  pause
  exit /b 1
)
py -c "import mutagen" 2>nul || (
  echo First run: installing mutagen...
  py -m pip install --user --quiet -r requirements.txt || (pause & exit /b 1)
)
start "" pyw -m djay2serato --gui %*
