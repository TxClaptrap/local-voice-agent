# Afinar Qwen3-TTS con tu propia voz

Receta completa, con los errores que hay que evitar. Tal como se usó para
conseguir el modelo de este proyecto (2,8 h de audio, 5 épocas, GPU de 16 GB).

## 0. Antes de empezar

- **GPU**: 16 GB encajan con el 1.7B en bf16, `batch_size=1` y acumulación 8.
  Con 12 GB, usad el 0.6B (misma velocidad y timbre parecido, pero a veces entra
  en bucle; con `repetition_penalty=1.10` se domina).
- **Datos**: 2-3 h de una sola persona, limpio y sin música. Con 3-10 s solo hay
  clonación zero-shot (parecido, no identidad).
- **Python**: 3.12. `pip install qwen-tts` (0.1.1 cuando se escribió esto).

## 1. Preparar el dataset (24 kHz, mono)

El pipeline de entrenamiento **exige 24 kHz** y falla con otra frecuencia.

```bash
bash finetune/01_dataset.sh /ruta/a/tus/audios metadata.csv data24k
```

Genera `train_raw24.jsonl` con `{audio, text, ref_audio}` por línea. Reglas:

- `ref_audio`: **la misma** muestra corta (3-6 s) en todas las líneas.
- El texto debe coincidir **exactamente** con el audio (sin inventar ni resumir).
- Nada de clips con eco, música o efectos: el modelo aprende el ruido.

Después, extraer los códigos de audio:

```bash
python Qwen3-TTS/finetuning/prepare_data.py \
  --device cuda:0 --tokenizer_model_path Qwen/Qwen3-TTS-Tokenizer-12Hz \
  --input_jsonl train_raw24.jsonl --output_jsonl train_codes24.jsonl
```

## 2. Los cuatro bugs del pipeline oficial

Los scripts de `QwenLM/Qwen3-TTS/finetuning` **están rotos**: la loss baja pero
el modelo genera ruido o habla acelerado. Usad el fork corregido
(`zhyuan11/Qwen3-TTS-Finetuning`) y aplicad este parche a la librería:

```diff
- loss = self.loss_function(logits=logits, labels=labels, vocab_size=..., **kwargs)
+ loss = torch.nn.functional.cross_entropy(
+     logits.reshape(-1, self.config.vocab_size), labels.reshape(-1), ignore_index=-100)
```

Los cuatro fallos, en corto:

1. **Falta `text_projection`** en entrenamiento (la inferencia sí lo aplica) →
   ruido. Issue #39.
2. **Doble desplazamiento de labels** → habla cada vez más rápido. Issue #179.
3. **Sub-talker con el mismo problema** → más ruido (parche de librería).
4. **Nombre del hablante en mayúsculas** → luego no lo encuentra al inferir.

Señal de alarma: **loss inicial ~13-22** (lo correcto es ~2,5-3).

## 3. Entrenar

```bash
bash finetune/02_entrenar.sh train_codes24.jsonl mi_voz 5 2e-6
```

- **`lr 2e-6`**. Con `2e-5` (el valor del ejemplo oficial) el modelo se
  descarrila en la primera época.
- **5-10 épocas**. Converge hacia la 3-5; más allá no mejora el timbre.
- Cada época guarda `checkpoint-epoch-N/` (3,8 GB el 1.7B).
- La voz queda en la fila **3000** del embedding del checkpoint.

## 4. Reanudar (opcional)

El script oficial no soporta reanudar: al cargar un checkpoint ya afinado no hay
`speaker_encoder` y peta con `NoneType`. Parche:

```python
if model.speaker_encoder is None:
    spk = model.talker.model.codec_embedding.weight[3000].to(model.dtype)
    speaker_embedding = spk.unsqueeze(0).expand(ref_mels.size(0), -1)
```

Después, `--init_model_path` apuntando al último checkpoint en vez del modelo base.

## 5. Comprobar

```bash
bash finetune/03_probar.sh models/qwen_ft/checkpoint-epoch-4
```

Genera frases con `speaker="mi_voz"` y las mide. Criterios razonables:

| Medida | Objetivo |
|---|---|
| Dicción (Whisper, texto exacto) | > 95 % |
| Timbre (CAM++, `tools/timbre.py`) | > 0,75 sin conversión |
| RTF de generación | < 1,0 |

Ajustes de inferencia que marcan la diferencia:

```
temperature=0.6          repetir 4 veces y quedarse la mejor
repetition_penalty=1.10  (1.0: bucles; 1.25: destroza el timbre)
max_new_tokens = min(512, max(96, len(texto) * 1.5))
```

## 6. Lo que NO funciona (probado y descartado)

- **Greedy (`do_sample=False`)**: 63 % de dicción, repite y genera 70 s de basura.
- **`instruct`** para forzar tono robótico: empeora el timbre (0,77 → 0,67).
- **Más épocas** para ganar el "punto" del personaje: no aparece.
- **flash-attn**: mismo RTF (0,85). El cuello está en el bucle de códigos.
- **Modelo 0.6B**: misma velocidad y a veces bucle. Solo útil con 12 GB de VRAM.
- **RVC** como capa de timbre: se come consonantes ("hambre" → "ambi").
- **`length_adjust` 1.15 en Seed-VC**: mejora una frase y empeora la dicción global.

## 7. Datos del modelo de este proyecto (referencia)

2.975 clips / 2,65 h de audio de una sola voz (~3.060 frases tras filtrar). Entrenamiento: 5 épocas, `lr 2e-6`, batch 1 +
acumulación 8, ~40 min/época en RTX 5070 Ti. Loss final ~2,8-3,4.
Resultado: dicción 95-99 %, timbre 0,78 sin conversión y 0,89 con Seed-VC.

> Los pesos y el dataset **no** se distribuyen: son material de terceros. Esta
> carpeta es la receta, no el material.
