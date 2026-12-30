#!/usr/bin/env bash
# agent.sh -- arranca, para o mira los servicios del asistente.
#
#   bash deploy/agent.sh on|off|estado|logs [servicio]
#
# Usa systemd de usuario si esta disponible; si no, lanza los procesos a mano.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SERVICIOS=(agent-tts agent-vc agent-web)

hay_systemd() {
    systemctl --user show-environment >/dev/null 2>&1
}

puerto_vivo() {
    if command -v ss >/dev/null 2>&1; then
        ss -ltnH "sport = :$1" 2>/dev/null | grep -q .
    else
        timeout 1 bash -c "exec 3<>/dev/tcp/127.0.0.1/$1" 2>/dev/null
    fi
}

case "${1:-estado}" in
    on)
        if hay_systemd; then
            systemctl --user start "${SERVICIOS[@]}"
            echo "servicios arrancados (systemd)"
        else
            echo "sin systemd: arranco a mano"
            .venv-vllm/bin/vllm serve "$ROOT/models/qwen_ft/checkpoint-epoch-4" \
                --deploy-config "$ROOT/deploy/vllm_qwen3_tts.yaml" \
                --omni --host 127.0.0.1 --port 8760 --trust-remote-code \
                >/tmp/agent-tts.log 2>&1 &
            .venv-vc/bin/python tts/vc_server.py >/tmp/agent-vc.log 2>&1 &
            .venv/bin/python server/server.py --host 0.0.0.0 --port 8899 \
                --ssl-certfile certs/server.crt --ssl-keyfile certs/server.key \
                >/tmp/agent-web.log 2>&1 &
        fi
        echo -n "esperando a TTS, Seed-VC y webapp"
        for _ in $(seq 1 150); do
            if puerto_vivo 8760 && puerto_vivo 8757 && puerto_vivo 8899; then
                break
            fi
            echo -n "."
            sleep 2
        done
        echo
        if ! (puerto_vivo 8760 && puerto_vivo 8757 && puerto_vivo 8899); then
            echo "ERROR: no todos los servicios han arrancado (8760/8757/8899)." >&2
            exit 1
        fi
        echo "servicios listos"
        ;;
    off)
        if hay_systemd; then
            systemctl --user stop "${SERVICIOS[@]}"
            echo "servicios parados (systemd)"
        else
            pkill -f vllm_omni 2>/dev/null
            pkill -f "vllm serve" 2>/dev/null
            pkill -f qwen_server.py 2>/dev/null
            pkill -f vc_server.py 2>/dev/null
            pkill -f "server.py --host" 2>/dev/null
            echo "procesos parados"
        fi
        for _ in $(seq 1 10); do
            if ! (puerto_vivo 8760 || puerto_vivo 8757 || puerto_vivo 8899); then
                break
            fi
            sleep 1
        done
        ;;
    estado)
        for s in "${SERVICIOS[@]}"; do
            if hay_systemd; then
                printf "%-14s %s\n" "$s" "$(systemctl --user is-active "$s" 2>/dev/null)"
            fi
        done
        puerto_vivo 8760 && echo "TTS Qwen (8760): responde" || echo "TTS Qwen (8760): NO responde"
        puerto_vivo 8757 && echo "Seed-VC  (8757): responde" || echo "Seed-VC  (8757): NO responde"
        puerto_vivo 8899 && echo "webapp   (8899): responde" || echo "webapp   (8899): NO responde"
        ;;
    logs)
        if hay_systemd; then
            journalctl --user -u "${2:-agent-web}" -n 80 --no-pager
        else
            tail -n 80 "/tmp/agent-${2:-web}.log" 2>/dev/null
        fi
        ;;
    *)
        echo "uso: $0 on|off|estado|logs [servicio]"
        exit 1
        ;;
esac
