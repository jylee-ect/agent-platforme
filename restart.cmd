@echo off
rem Stop the running services of the platform and start them again. Ctrl+C stops them.
"%~dp0.venv\Scripts\python.exe" "%~dp0run_all.py" --restart %*
