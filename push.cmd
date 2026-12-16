@echo off
rem Runs push.ps1 without changing the machine's script execution policy.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0push.ps1"
