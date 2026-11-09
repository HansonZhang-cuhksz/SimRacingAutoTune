@echo off
setlocal
cd /d "%~dp0"

set "PYTHON_EXE="

if exist "%~dp0runtime\python.exe" (
    set "PYTHON_EXE=%~dp0runtime\python.exe"
    set "PATH=%~dp0runtime;%~dp0runtime\Library\bin;%~dp0runtime\Scripts;%PATH%"
) else if exist "%USERPROFILE%\miniconda3\envs\ACAutoTune\python.exe" (
    set "PYTHON_EXE=%USERPROFILE%\miniconda3\envs\ACAutoTune\python.exe"
    set "PATH=%USERPROFILE%\miniconda3\envs\ACAutoTune;%USERPROFILE%\miniconda3\envs\ACAutoTune\Library\bin;%USERPROFILE%\miniconda3\envs\ACAutoTune\Scripts;%PATH%"
) else if exist "C:\Users\zshha\miniconda3\envs\ACAutoTune\python.exe" (
    set "PYTHON_EXE=C:\Users\zshha\miniconda3\envs\ACAutoTune\python.exe"
    set "PATH=C:\Users\zshha\miniconda3\envs\ACAutoTune;C:\Users\zshha\miniconda3\envs\ACAutoTune\Library\bin;C:\Users\zshha\miniconda3\envs\ACAutoTune\Scripts;%PATH%"
) else if defined CONDA_PREFIX (
    if exist "%CONDA_PREFIX%\python.exe" (
        set "PYTHON_EXE=%CONDA_PREFIX%\python.exe"
        set "PATH=%CONDA_PREFIX%;%CONDA_PREFIX%\Library\bin;%CONDA_PREFIX%\Scripts;%PATH%"
    )
) else (
    for %%P in (python.exe) do set "PYTHON_EXE=%%~$PATH:P"
)

if not defined PYTHON_EXE (
    echo [ERROR] Could not locate Python environment.
    echo Please make sure the bundled runtime/ folder is intact.
    pause
    exit /b 1
)

"%PYTHON_EXE%" "%~dp0run_app.py" %*
exit /b %ERRORLEVEL%
