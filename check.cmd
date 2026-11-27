@echo off
REM Run check.ps1 bypassing execution policy (Windows blocks unsigned .ps1).
REM Usage: check.cmd   or   check.cmd -SkipSmoke
setlocal
where pwsh >nul 2>nul
if %ERRORLEVEL%==0 (
    pwsh -NoProfile -ExecutionPolicy Bypass -File "%~dp0check.ps1" %*
) else (
    powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0check.ps1" %*
)
exit /b %ERRORLEVEL%
