#!/usr/bin/env bash
# 02_entrenar.sh -- fine-tuning de Qwen3-TTS CON LOS BUGS CORREGIDOS.
#
#   bash finetune/02_entrenar.sh train_codes24.jsonl mi_voz [epocas] [lr] [1.7B|0.6B]
#
# Requiere el fork corregido (se clona solo si falta) y aplica el parche del
# sub-talker a la libreria qwen_tts instalada.
set -euo pipefail

JSONL="${1:?uso: 02_entrenar.sh <train_codes.jsonl> <nombre_voz> [epocas] [lr] [tamano]}"
VOZ="${2:?falta el nombre de la voz}"
EPOCAS="${3:-5}"
LR="${4:-2e-6}"
TAM="${5:-1.7B}"

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
PY=".venv-tts/bin/python"
[ -x "$PY" ] || { echo "falta $PY (ejecuta deploy/install.sh)"; exit 1; }
[ -f "$JSONL" ] || { echo "no existe $JSONL"; exit 1; }

FORK="$ROOT/.qwen-fork"
if [ ! -d "$FORK" ]; then
    echo "== clonando el fork corregido =="
    git clone --depth 1 https://github.com/zhyuan11/Qwen3-TTS-Finetuning.git "$FORK"
fi

echo "== parche del sub-talker (bug 3) =="
"$PY" - <<'PY'
import os, qwen_tts
f = os.path.join(os.path.dirname(qwen_tts.__file__), "core", "models", "modeling_qwen3_tts.py")
viejo = ("            loss = self.loss_function(logits=logits, labels=labels, "
         "vocab_size=self.config.vocab_size, **kwargs)\n")
nuevo = ("            import torch.nn.functional as _F\n"
         "            loss = _F.cross_entropy(\n"
         "                logits.reshape(-1, self.config.vocab_size),\n"
         "                labels.reshape(-1), ignore_index=-100)\n")
lineas = open(f, encoding="utf-8").readlines()
ini = next(i for i, l in enumerate(lineas) if "def forward_finetune" in l)
fin = next(i for i, l in enumerate(lineas[ini:], ini) if "def forward(" in l)
for i in range(ini, fin):
    if lineas[i] == viejo:
        lineas[i] = nuevo
        open(f, "w", encoding="utf-8").writelines(lineas)
        print("  parche aplicado")
        break
else:
    print("  ya estaba aplicado")
PY

echo "== buscando el modelo base =="
BASE_DIR="$HOME/.cache/huggingface/hub/models--Qwen--Qwen3-TTS-12Hz-${TAM}-Base/snapshots"
MODELO_LOCAL=$(ls -d "$BASE_DIR"/*/ 2>/dev/null | head -1 || true)
if [ -z "$MODELO_LOCAL" ]; then
    echo "  no esta en cache; descargando..."
    "$PY" -c "from huggingface_hub import snapshot_download; snapshot_download('Qwen/Qwen3-TTS-12Hz-${TAM}-Base')" >/dev/null
    MODELO_LOCAL=$(ls -d "$BASE_DIR"/*/ 2>/dev/null | head -1)
fi
echo "  base: $MODELO_LOCAL"

echo "== entrenando: $EPOCAS epocas, lr $LR, voz '$VOZ' =="
echo "inicio: $(date '+%d/%m/%Y %H:%M:%S')"
cd "$FORK"
"$ROOT/$PY" sft_12hz.py \
    --init_model_path "$MODELO_LOCAL" \
    --output_model_path "$ROOT/models/qwen_ft" \
    --train_jsonl "$ROOT/$JSONL" \
    --batch_size 1 --lr "$LR" --num_epochs "$EPOCAS" \
    --speaker_name "$VOZ"
echo "fin: $(date '+%d/%m/%Y %H:%M:%S')"
ls -d "$ROOT"/models/qwen_ft/checkpoint-epoch-* 2>/dev/null | tail -3
