@echo off
setlocal
cd /d "%~dp0"

set "PYTHON_EXE="

if exist "%~dp0runtime\python.exe" (
    set "PYTHON_EXE=%~dp0runtime\python.exe"
) else if exist "%USERPROFILE%\miniconda3\envs\ACAutoTune\python.exe" (
    set "PYTHON_EXE=%USERPROFILE%\miniconda3\envs\ACAutoTune\python.exe"
) else if exist "C:\Users\zshha\miniconda3\envs\ACAutoTune\python.exe" (
    set "PYTHON_EXE=C:\Users\zshha\miniconda3\envs\ACAutoTune\python.exe"
) else if defined CONDA_PREFIX (
    if exist "%CONDA_PREFIX%\python.exe" set "PYTHON_EXE=%CONDA_PREFIX%\python.exe"
) else (
    for %%P in (python.exe) do set "PYTHON_EXE=%%~$PATH:P"
)

if not defined PYTHON_EXE (
    echo Error: Could not locate Python environment.
    echo Please install Python 3.10+ or run setup_env.bat
    pause
    exit /b 1
)

"%PYTHON_EXE%" "%~dp0run_app.py" %*
exit /b %ERRORLEVEL%
