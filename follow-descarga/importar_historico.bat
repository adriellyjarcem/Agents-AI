@echo off
rem Traz o historico de antes de ligar o monitor: arraste o .zip exportado do grupo para cima deste arquivo.
rem (Grupo > Mais > Exportar conversa > Sem midia). Pode rodar com o monitor ligado.
title Importar historico - Follow de descarga
cd /d "%~dp0"

if "%~1"=="" (
  echo Arraste o .zip exportado do grupo para cima deste arquivo,
  echo ou rode no cmd:  py monitor_follow.py --importar "caminho\do\arquivo.zip"
  pause
  exit /b 1
)

set PY=
py -3 --version >nul 2>nul && set PY=py -3
if not defined PY (
  python --version >nul 2>nul && set PY=python
)
%PY% monitor_follow.py --importar "%~1"
echo.
pause
