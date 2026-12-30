#!/usr/bin/env bash
# install.sh -- Prepara el asistente entero en Linux (o WSL2 con systemd).
#
#   bash deploy/install.sh              # base (webapp + seed-vc + qwen)
#   bash deploy/install.sh --pipecat    # ademas el extra de la fase 2
#
# Crea cuatro entornos virtuales e instala dependencias VERIFICADAS:
# .venv (webapp+ASR), .venv-vc (Seed-VC), .venv-tts (Qwen legacy) y
# .venv-vllm (Qwen servido con vLLM-Omni). No descarga modelos: eso es
# deploy/descargar_modelos.py.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
CON_PIPECAT=0
[ "${1:-}" = "--pipecat" ] && CON_PIPECAT=1

UV_BIN="$(command -v uv 2>/dev/null || true)"
[ -z "$UV_BIN" ] && [ -x "$HOME/.local/bin/uv" ] && UV_BIN="$HOME/.local/bin/uv"

PY="${CLAPTRAP_PYTHON:-python3.12}"
if ! command -v "$PY" >/dev/null 2>&1; then
    if command -v python3 >/dev/null 2>&1 && \
       python3 -c 'import sys; raise SystemExit(0 if sys.version_info[:2] == (3, 12) else 1)' 2>/dev/null; then
        PY=python3
    else
        UV="$(command -v uv 2>/dev/null || true)"
        [ -z "$UV" ] && [ -x "$HOME/.local/bin/uv" ] && UV="$HOME/.local/bin/uv"
        PY=""
        if [ -n "$UV" ]; then
            PY="$("$UV" python find 3.12 2>/dev/null || true)"
        fi
        if [ -z "$PY" ]; then
            for candidato in "$HOME"/.local/share/uv/python/cpython-3.12*/bin/python3.12; do
                if [ -x "$candidato" ]; then PY="$candidato"; break; fi
            done
        fi
    fi
fi

echo "== install =="
echo "raiz:   $ROOT"
if [ -z "${PY:-}" ] || ! command -v "$PY" >/dev/null 2>&1; then
    echo "FALTA python3.12 (apt install python3.12 python3.12-venv, o uv python install 3.12)"
    exit 1
fi
$PY --version 2>&1

TORCH="2.11.0"
TORCHVISION="0.26.0"
TORCHCODEC="1.0.0"
TRANSFORMERS="5.27.1"

echo
echo "== 1/6  comprobaciones =="
if command -v nvidia-smi >/dev/null; then
    nvidia-smi --query-gpu=name,memory.total --format=csv,noheader
else
    echo "AVISO: sin nvidia-smi. Qwen y Seed-VC iran lentos (o no iran)."
fi
systemctl --user show-environment >/dev/null 2>&1 \
    && echo "systemd de usuario: OK" \
    || echo "AVISO: sin systemd de usuario; usa deploy/agent.sh a mano."
[ -f certs/server.crt ] || echo "AVISO: faltan certs/server.crt y certs/server.key (mira certs/README.md)"
[ -f .env ] || echo "nota: no hay .env; se creara uno desde el ejemplo al final"

crear_venv() {
    local dir="$1"
    if [ -x "$dir/bin/python" ]; then
        echo "  $dir ya existe"
    else
        echo "  creando $dir"
        $PY -m venv "$dir"
    fi
    "$dir/bin/python" -m pip install -q --upgrade pip wheel "setuptools<82"
}

echo
echo "== 2/6  webapp + ASR (.venv) =="
crear_venv .venv
.venv/bin/python -m pip install -q \
    "fastapi==0.170.4" "uvicorn[standard]==0.58.0" "httpx==0.29.0" \
    "python-dotenv==1.2.5" "pydantic==2.14.4" "websockets==17.4" \
    "av==18.1.1" "edge-tts==7.4.2" "faster-whisper==1.2.1" \
    "sherpa-onnx==2.0.4" "pygame==2.6.1" "soundfile==0.14.0" \
    "librosa==1.0.1" "numpy==2.5.5" \
    "nvidia-cublas-cu12==12.9.2.10" "nvidia-cudnn-cu12==9.29.0.40" \
    "nvidia-cuda-nvrtc-cu12==12.9.86"

echo
echo "== 3/6  Seed-VC (.venv-vc) =="
crear_venv .venv-vc
# Fijamos torch/torchvision desde el indice cu128. Si torchvision se instala
# desde PyPI sin pin, arrastra un torch nuevo donde ya no existe
# torch.jit.script y Seed-VC 0.4.3 no importa.
.venv-vc/bin/python -m pip install -q \
    "torch==$TORCH" "torchaudio==$TORCH" "torchvision==$TORCHVISION" \
    --index-url https://download.pytorch.org/whl/cu128
# OJO: --no-deps para que seed-vc no arrastre un torch de CPU encima del cu128.
.venv-vc/bin/python -m pip install -q --no-deps "seed-vc==0.4.3"
.venv-vc/bin/python -m pip install -q --no-deps "torchcodec==$TORCHCODEC"
.venv-vc/bin/python -m pip install -q \
    "numpy<2" scipy librosa soundfile einops munch "omegaconf==2.3.1" pyyaml \
    safetensors tqdm "transformers==$TRANSFORMERS" \
    "accelerate==1.16.0" "argbind==0.3.9" "ffmpy==1.0.0" "flatten-dict==0.6.0" \
    "hydra-core==1.3.2" "importlib-resources==7.1.0" "ipython==9.19.1" \
    "jiwer==3.0.3" "julius==0.2.8" "markdown2==2.5.6" "matplotlib==3.11.2" \
    "pydub==0.25.1" "pyloudnorm==0.2.0" "pystoi==0.4.1" "python-dotenv==1.2.4" \
    "randomname==0.2.1" "resemblyzer==0.1.4" "tensorboard==2.22.0" \
    "protobuf==7.37.1" "torch-stoi"
# seed-vc 0.4.3 usa una firma antigua de BigVGAN que rompe con huggingface-hub 2.x.
.venv-vc/bin/python deploy/parche_seed_vc.py

echo
echo "== 4/6  Qwen3-TTS (.venv-tts) =="
crear_venv .venv-tts
.venv-tts/bin/python -m pip install -q \
    "torch==$TORCH" "torchaudio==$TORCH" \
    --index-url https://download.pytorch.org/whl/cu128
.venv-tts/bin/python -m pip install -q "qwen-tts==0.1.1" soundfile numpy

echo
echo "== 4b/6  vLLM-Omni (.venv-vllm) =="
if [ -n "$UV_BIN" ]; then
    if [ -x .venv-vllm/bin/python ]; then
        echo "  .venv-vllm ya existe"
    else
        echo "  creando .venv-vllm"
        "$UV_BIN" venv --python 3.12 --seed .venv-vllm
    fi
    "$UV_BIN" pip install --python .venv-vllm/bin/python -q \
        "vllm==0.34.0" --torch-backend=cu130
    "$UV_BIN" pip install --python .venv-vllm/bin/python -q "vllm-omni==0.34.0"
    "$UV_BIN" pip check --python .venv-vllm/bin/python
else
    echo "  AVISO: falta uv; instala uv y ejecuta:"
    echo "    uv venv --python 3.12 --seed .venv-vllm"
    echo "    uv pip install --python .venv-vllm/bin/python vllm==0.34.0 --torch-backend=cu130"
    echo "    uv pip install --python .venv-vllm/bin/python vllm-omni==0.34.0"
fi

if [ "$CON_PIPECAT" = "1" ]; then
    echo
    echo "== 4b/6  extra fase 2: Pipecat (.venv-tts) =="
    .venv-tts/bin/python -m pip install -q "pipecat-ai==1.19.0"
fi

echo
echo "== 5/6  comprobacion de CUDA =="
.venv-vc/bin/python -c "import torch; print('  seed-vc torch', torch.__version__, 'cuda', torch.cuda.is_available())"
.venv-tts/bin/python -c "import torch; print('  qwen    torch', torch.__version__, 'cuda', torch.cuda.is_available())"
.venv/bin/python -c "import fastapi, faster_whisper, pygame; print('  webapp imports OK')"
.venv-vc/bin/python -c "import seed_vc.inference; print('  seed_vc imports OK')"
.venv-tts/bin/python -c "import qwen_tts; print('  qwen_tts legacy imports OK')"
if [ -x .venv-vllm/bin/python ]; then
    .venv-vllm/bin/python -c "import torch, vllm, vllm_omni; print('  vllm', vllm.__version__, 'torch', torch.__version__)"
fi

echo
echo "== 6/6  configuracion y servicios =="
if [ ! -f .env ]; then cp deploy/.env.example .env; echo "  .env creado (rellena OPENROUTER_API_KEY)"; fi
mkdir -p "$HOME/.config/systemd/user"
for unidad in deploy/services/*.service; do
    sed -e "s|@ROOT@|$ROOT|g" "$unidad" > "$HOME/.config/systemd/user/$(basename "$unidad")"
done
systemctl --user daemon-reload 2>/dev/null || true
systemctl --user enable agent-tts agent-vc agent-web 2>/dev/null \
    && echo "  servicios habilitados" || echo "  (sin systemd: arranca con deploy/agent.sh)"

cat <<FINAL

== LISTO ==

1) Pesos:   .venv-tts/bin/python deploy/descargar_modelos.py
2) Arranca: bash deploy/agent.sh on
3) Estado:  bash deploy/agent.sh estado
4) Web:     https://localhost:8899
FINAL
