@echo off
setlocal
title Iniciar Claptrap Voz
echo Arrancando servicios de Claptrap en WSL...
echo (vLLM-Omni puede tardar 2-3 minutos la primera vez)
echo.
wsl.exe -d Ubuntu -u zi0n -- bash -lc "cd ~/code/proyectos/local-voice-agent && bash deploy/agent.sh on && bash deploy/agent.sh estado"
if errorlevel 1 (
    echo.
    echo No se han podido arrancar todos los servicios. Mira la salida de arriba.
) else (
    echo.
    echo Listo. Web: https://localhost:8899
)
echo.
pause
endlocal
