@echo off
rem Start every service of the platform (mock systems, backend + portal, Streamlit). Ctrl+C stops them.
"%~dp0.venv\Scripts\python.exe" "%~dp0run_all.py" %*
