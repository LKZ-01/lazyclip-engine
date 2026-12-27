@echo off
cd /d "%~dp0"
if exist "%LOCALAPPDATA%\LazyClipEngine\publish-venv\Scripts\python.exe" (
    "%LOCALAPPDATA%\LazyClipEngine\publish-venv\Scripts\python.exe" -m lazyclip monitor
) else (
    python -m lazyclip monitor
)
if errorlevel 1 pause

