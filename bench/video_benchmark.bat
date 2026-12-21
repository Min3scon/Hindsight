@echo off
rem One-click video benchmark. Needs Blender 4.2 or newer; nothing is installed and nothing is sent anywhere.
rem Double-click it, or drag blender.exe onto it when Blender is in an unusual place.
setlocal
cd /d "%~dp0"
set "B=%~1"
if not defined B if exist "%ProgramFiles(x86)%\Steam\steamapps\common\Blender\blender.exe" set "B=%ProgramFiles(x86)%\Steam\steamapps\common\Blender\blender.exe"
if not defined B for /d %%D in ("%ProgramFiles%\Blender Foundation\Blender *") do if exist "%%D\blender.exe" set "B=%%D\blender.exe"
if not defined B (
  echo Blender was not found. Drag blender.exe onto this file to start.
  pause
  exit /b 1
)
set "PY="
for %%F in ("%B%") do for /d %%P in ("%%~dpF*.*") do if exist "%%P\python\bin\python.exe" set "PY=%%P\python\bin\python.exe"
if not defined PY (
  echo This Blender has no Python folder next to it: "%B%"
  pause
  exit /b 1
)
echo This takes a while, up to 30 minutes on a slow PC. Please leave the PC alone until it says Done.
"%PY%" -I bench_video_cpu.py run --plan oneclick --out hindsight-video-result.json --blender "%B%"
echo.
echo Send back the one file hindsight-video-result.json. You can open it in Notepad first:
echo it holds the processor, graphics card, Windows and Blender versions and timings, nothing about you.
pause
