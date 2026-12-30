#!/usr/bin/env bash
# instalar_accesos.sh -- copia los lanzadores a Windows y crea los accesos
# directos del escritorio (iniciar/parar). No toca el arranque de Windows.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
DEST_WIN="${CLAPTRAP_WIN_DIR:-/mnt/c/Claptrap/proyectos/local-voice-agent}"
WIN_USER="$(cmd.exe /c echo %USERNAME% 2>/dev/null | tr -d '\r' || true)"
if [ -z "$WIN_USER" ]; then
    echo "No puedo detectar el usuario de Windows (cmd.exe no responde)." >&2
    exit 1
fi

mkdir -p "$DEST_WIN"
sed 's/$/\r/' "$ROOT/deploy/windows/iniciar.bat" > "$DEST_WIN/Iniciar Claptrap Voz.bat"
sed 's/$/\r/' "$ROOT/deploy/windows/parar.bat" > "$DEST_WIN/Parar Claptrap Voz.bat"
cp "$ROOT/deploy/windows/instalar_accesos.ps1" "$DEST_WIN/instalar_accesos.ps1"

DEST_WIN_PS="$(wslpath -w "$DEST_WIN")"
powershell.exe -NoProfile -ExecutionPolicy Bypass \
    -File "$(wslpath -w "$DEST_WIN/instalar_accesos.ps1")" \
    -BatDir "$DEST_WIN_PS"

echo "Accesos directos listos en el escritorio de $WIN_USER."
