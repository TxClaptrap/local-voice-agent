@echo off
setlocal
title Parar Claptrap Voz
echo Parando servicios de Claptrap en WSL...
wsl.exe -d Ubuntu -u zi0n -- bash -lc "cd ~/code/proyectos/local-voice-agent && bash deploy/agent.sh off && bash deploy/agent.sh estado"
echo.
pause
endlocal
