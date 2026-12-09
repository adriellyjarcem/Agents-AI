@echo off
rem Liga o follow de descarga: le o grupo de logistica e grava a planilha na pasta "saida" ao lado.
rem Na primeira vez mostra o QR code: leia com o celular do numero que esta no grupo.
title Follow de descarga
cd /d "%~dp0"

set PY=
py -3 --version >nul 2>nul && set PY=py -3
if not defined PY (
  python --version >nul 2>nul && set PY=python
)
if not defined PY (
  echo Python nao encontrado. Rode o instalar.bat primeiro.
  pause
  exit /b 1
)

%PY% -c "import openpyxl, neonize" >nul 2>nul
if errorlevel 1 (
  echo Instalando o que falta, so desta vez...
  %PY% -m pip install openpyxl "neonize>=0.10,<0.11"
)

if not exist saida mkdir saida
%PY% monitorar_grupo.py --sem-estoque --follow-grupo "PUXADA#RETORNO" --follow-saida "%~dp0saida"
echo.
pause
