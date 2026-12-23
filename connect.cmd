@echo off
rem Connects Hiworks mail on Windows. No Python or administrator rights needed.
rem A private Python goes into %USERPROFILE%\.hiworks-chatgpt-mcp and is used only
rem when it matches the pinned SHA-256. (ASCII only: cmd misreads Korean text.)
setlocal EnableExtensions DisableDelayedExpansion

set "RELEASE=20261215"
set "VERSION=3.13.18"
set "TARGET=x86_64-pc-windows-msvc"
set "SHA256=8eeb270d51cc9cd544cb6c314719f170b251859b61016ec7915494d016ef5932"
if /i "%PROCESSOR_ARCHITECTURE%"=="ARM64" goto arm
if /i "%PROCESSOR_ARCHITEW6432%"=="ARM64" goto arm
goto ready
:arm
set "TARGET=aarch64-pc-windows-msvc"
set "SHA256=5c4f730b340221d5513ca9f6490d85e987b7ea295287534bd03a5b4712e0b6db"
:ready

set "SYS=%SystemRoot%\System32"
set "DATA=%USERPROFILE%\.hiworks-chatgpt-mcp"
set "PYTHON=%DATA%\python\python.exe"
set "BUILD=%VERSION%+%RELEASE%-%TARGET%"
set "WORK=%DATA%\download.%RANDOM%%RANDOM%"

if not exist "%PYTHON%" goto download
"%SYS%\findstr.exe" /l /x /c:"%BUILD%" "%DATA%\python\build.txt" >nul 2>&1 && goto run

:download
echo Downloading a private copy of Python (first time only, about 20 MB)...
mkdir "%WORK%" || exit /b 1
"%SYS%\curl.exe" -fL --proto "=https" --ssl-revoke-best-effort --retry 3 --progress-bar -o "%WORK%\python.tar.gz" "https://github.com/astral-sh/python-build-standalone/releases/download/%RELEASE%/cpython-%BUILD%-install_only_stripped.tar.gz"
if errorlevel 1 goto failed
"%SYS%\certutil.exe" -hashfile "%WORK%\python.tar.gz" SHA256 | "%SYS%\findstr.exe" /i /x /c:"%SHA256%" >nul
if errorlevel 1 goto mismatch
"%SYS%\tar.exe" -xzf "%WORK%\python.tar.gz" -C "%WORK%"
if errorlevel 1 goto failed
>"%WORK%\python\build.txt" echo %BUILD%
if exist "%DATA%\python" rmdir /s /q "%DATA%\python"
if exist "%DATA%\python" goto busy
move "%WORK%\python" "%DATA%\python" >nul
if errorlevel 1 goto failed
rmdir /s /q "%WORK%"

:run
if "%~1"=="" goto setup
"%PYTHON%" "%~dp0hiworks_mail_mcp.py" %*
exit /b %ERRORLEVEL%
:setup
"%PYTHON%" "%~dp0hiworks_mail_mcp.py" setup --window
exit /b %ERRORLEVEL%

:busy
echo Close the ChatGPT app completely and try again. 1>&2
goto cleanup
:mismatch
echo The downloaded file does not match the expected checksum. Stopped. 1>&2
goto cleanup
:failed
echo Could not download or unpack Python. Check the internet connection. 1>&2
:cleanup
rmdir /s /q "%WORK%" 2>nul
exit /b 1
