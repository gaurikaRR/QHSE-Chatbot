@echo off
cd /d "%~dp0"
echo Cleaning previous build...
rmdir /s /q dist 2>nul
rmdir /s /q build 2>nul
del qhse-chatbot.spec 2>nul

echo Building exe...
venv\Scripts\python.exe -m PyInstaller --onefile --name qhse-chatbot ^
  --add-data "index.html;." ^
  --add-data "setup.html;." ^
  --add-data "schema.sql;." ^
  --hidden-import psycopg2 ^
  --hidden-import pgvector.psycopg2 ^
  --collect-all fitz ^
  --collect-all docx ^
  main.py

if errorlevel 1 (
  echo BUILD FAILED.
  pause
  exit /b 1
)

echo Copying config.yaml to dist...
copy config.yaml dist\config.yaml

echo.
echo Done! Deliverables are in the dist\ folder:
echo   dist\qhse-chatbot.exe
echo   dist\config.yaml
echo.
pause
