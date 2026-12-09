@echo off
rem Instala o que o follow de descarga precisa. So precisa rodar uma vez.
title Instalar - Follow de descarga
cd /d "%~dp0"

set PY=
py -3 --version >nul 2>nul && set PY=py -3
if not defined PY (
  python --version >nul 2>nul && set PY=python
)
if not defined PY (
  echo Python nao encontrado.
  echo Baixe em https://www.python.org/downloads/ e marque "Add python.exe to PATH" na instalacao.
  pause
  exit /b 1
)

%PY% -m pip install --upgrade pip
%PY% -m pip install -r requirements.txt
%PY% -c "import openpyxl, neonize"
if errorlevel 1 (
  echo.
  echo A instalacao nao terminou. Copie as mensagens acima e envie para quem esta te ajudando.
  pause
  exit /b 1
)
echo.
echo Tudo pronto. Agora de dois cliques em iniciar.bat.
pause
