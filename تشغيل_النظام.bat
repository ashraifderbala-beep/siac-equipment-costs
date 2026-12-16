@echo off
setlocal
title SIAC Equipment Cost System
cd /d "%~dp0"

if not exist "app.py" (
    echo ERROR: app.py was not found in:
    echo %~dp0
    pause
    exit /b 1
)

if exist ".venv\Scripts\python.exe" (
    set "PYTHON=.venv\Scripts\python.exe"
) else (
    where py >nul 2>nul
    if not errorlevel 1 (
        set "PYTHON=py -3"
    ) else (
        where python >nul 2>nul
        if not errorlevel 1 (
            set "PYTHON=python"
        ) else (
            echo ERROR: Python 3 was not found.
            echo Install Python 3 from https://www.python.org/downloads/
            echo During setup, enable "Add python.exe to PATH".
            pause
            exit /b 1
        )
    )
)

%PYTHON% -c "import streamlit, pandas, openpyxl, xlsxwriter" >nul 2>nul
if errorlevel 1 (
    echo Installing the required packages. This may take a few minutes...
    %PYTHON% -m pip install -r "%~dp0requirements.txt"
    if errorlevel 1 (
        echo.
        echo ERROR: Package installation failed. Check your internet connection and Python installation.
        pause
        exit /b 1
    )
)

echo Starting the system...
echo Leave this window open while you use the application.
echo Address: http://127.0.0.1:8501
echo Press Ctrl+C in this window to stop the system.
echo.
%PYTHON% -m streamlit run "%~dp0app.py" --server.address 127.0.0.1 --server.port 8501
set "APP_EXIT_CODE=%ERRORLEVEL%"

if not "%APP_EXIT_CODE%"=="0" (
    echo.
    echo The application stopped with an error. Read the message above.
)
pause
exit /b %APP_EXIT_CODE%
