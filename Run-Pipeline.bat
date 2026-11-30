@echo off
title .oPipeline Toolkit
cd /d "%~dp0"

REM Clear screen at start
cls

echo Starting .oPipeline Toolkit...
echo.

REM Check if Python is available
where python >nul 2>nul
if %errorlevel% neq 0 (
    echo ERROR: Python is not installed or not in PATH.
    echo Please install Python 3.8+ from https://www.python.org/downloads/
    echo.
    pause
    exit /b 1
)

REM Run the pipeline
python "%~dp0pipeline.py"

if %errorlevel% neq 0 (
    echo.
    echo ERROR: Pipeline exited with code %errorlevel%
    echo Check the logs in output\logs\pipeline.log for details.
    pause
)

REM Keep window open if user wants to see output
echo.
echo Pipeline finished.
pause