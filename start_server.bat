@echo off
cd /d "%~dp0"
echo Starting QHSE Assistant server...
echo Once it says "Application startup complete", open http://127.0.0.1:8000/ in your browser.
echo Keep this window open while you use the chatbot. Close it to stop the server.
echo.
venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000
pause
