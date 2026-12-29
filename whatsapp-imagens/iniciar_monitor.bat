@echo off
rem Deixa o monitor do grupo rodando. Se ele parar (sem internet, por exemplo), abre de novo em 30 s.
rem Na primeira vez: leia o QR code com o celular e escolha o grupo.
rem Para rodar sem janela, use o iniciar_oculto.vbs. Para parar: parar_monitor.bat
title Monitor - Informe Estoque Visual
cd /d "%~dp0"
if exist parar.flag del parar.flag

set PY=
py -3 --version >nul 2>nul && set PY=py -3
if not defined PY (
  python --version >nul 2>nul && set PY=python
)
if not defined PY (
  echo Python nao encontrado. Rode o instalar.bat primeiro.
  call :pausa
  exit /b 1
)

rem Confere as bibliotecas que esta pasta usa (OCR so quando le o estoque); se faltar, instala
set CHECAR=import json,os;c=json.load(open('config.json',encoding='utf-8')) if os.path.exists('config.json') else {};import openpyxl,neonize;exec('import PIL,numpy,rapidocr,onnxruntime') if c.get('estoque',True) else None
%PY% -c "%CHECAR%" >nul 2>nul
if errorlevel 1 (
  echo Faltam bibliotecas. Instalando agora, so desta vez (pode levar alguns minutos^)...
  echo.
  %PY% -m pip install -r requirements.txt
  %PY% -c "%CHECAR%"
  if errorlevel 1 (
    echo.
    echo A instalacao nao terminou. Copie as mensagens acima e envie para quem esta te ajudando.
    call :pausa
    exit /b 1
  )
  echo.
  echo Bibliotecas instaladas.
  echo.
)

:inicio
if exist parar.flag goto parado
%PY% monitorar_grupo.py %*
rem Codigo 4: o WhatsApp recusou a versao da biblioteca (ou nao conectou): atualiza e abre de novo
if errorlevel 4 if not errorlevel 5 (
  echo Atualizando a biblioteca do WhatsApp (neonize^)...
  %PY% -m pip install --upgrade neonize
  %PY% -c "import datetime; open('neonize_atualizado_em.txt','w').write(datetime.datetime.now().isoformat())"
  goto inicio
)
rem Codigo 3: ja existe um monitor rodando; nao abre outro
if errorlevel 3 if not errorlevel 4 (
  call :pausa
  exit /b 0
)
if exist parar.flag goto parado
echo.
echo O monitor parou. Abrindo de novo em 30 segundos (feche esta janela para parar de vez).
timeout /t 30 /nobreak >nul
goto inicio

:parado
del parar.flag >nul 2>nul
echo Monitor parado.
exit /b 0

:pausa
rem No modo oculto nao ha ninguem para apertar uma tecla
if not defined MONITOR_OCULTO pause
exit /b 0
