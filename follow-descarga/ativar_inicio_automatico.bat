@echo off
rem Faz o monitor do follow abrir sozinho, sem janela, toda vez que voce entrar no Windows.
rem Rodar de novo desativa.
cd /d "%~dp0"
for %%I in ("%~dp0.") do set "NOME_PASTA=%%~nxI"
set "ATALHO=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\Follow de descarga - %NOME_PASTA%.bat"

if exist "%ATALHO%" (
  del "%ATALHO%"
  echo Inicio automatico DESATIVADO.
  pause
  exit /b 0
)

if not exist config.json (
  echo Antes, rode o iniciar.bat uma vez: leia o QR code e escolha o grupo.
  pause
  exit /b 1
)

> "%ATALHO%" echo @echo off
>> "%ATALHO%" echo start "" wscript.exe "%~dp0iniciar_oculto.vbs"
echo Inicio automatico ATIVADO: o monitor abre escondido sempre que voce entrar no Windows.
echo Para desativar, rode este arquivo de novo.
pause
