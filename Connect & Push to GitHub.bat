@echo off
title Connect & Push SpectraStudy to GitHub
cd /d "%~dp0"
set "PATH=C:\Program Files\Git\cmd;%PATH%"
echo.
echo ================================================================
echo  Step 1: Create the GitHub repository "SpectraStudy" (Public)
echo  Opening https://github.com/new?name=SpectraStudy^&visibility=public
echo  Click "Create repository" in your browser, then return here.
echo ================================================================
start "" "https://github.com/new?name=SpectraStudy&visibility=public"
pause
echo.
echo Step 2: Signing in (if prompted) and pushing code + release tags...
git push -u origin main --tags
if %ERRORLEVEL% NEQ 0 (
    echo.
    echo Push failed. Ensure repository "SpectraStudy" exists under aarush230908-lgtm and sign in when prompted.
    pause
    exit /b 1
)
echo.
echo SUCCESS! GitHub Actions is now building and publishing automatically!
echo Opening Actions progress & Releases page...
start "" "https://github.com/aarush230908-lgtm/SpectraStudy/actions"
pause
