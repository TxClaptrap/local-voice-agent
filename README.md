# local-voice-agent

Asistente de voz **local** y de baja latencia: hablas por el micro, se transcribe,
un LLM responde en streaming y la respuesta suena con **una voz clonada** que
entrenas tú mismo. Funciona en Linux o WSL2 con una GPU NVIDIA normal.

> Proyecto personal, **sin ánimo de lucro** y no afiliado a ningún estudio ni
> titular de terceros.
> Este repositorio **no incluye ni distribuye ninguna voz, modelo entrenado,
> dataset ni material de terceros**: incluye la herramienta para que te hagas
> la tuya.

## Por qué existe

Los asistentes de voz comerciales no te dejan usar *tu* voz, y los modelos de
clonación sueltos no resuelven la conversación (turnos, interrupciones,
latencia). Esto junta las dos cosas y funciona en un PC normal.

## Cómo funciona

```
micro -> faster-whisper (GPU) -> LLM (OpenAI-compatible, streaming)
      -> divisor de frases (empieza por la primera coma)
      -> TTS clonado (Qwen3-TTS afinado, puerto 8760)
      -> conversión de timbre (Seed-VC, puerto 8757)
      -> wav al navegador (PWA, HTTPS en el puerto 8899)
```

Mientras el modelo piensa, suenan **frases de relleno** pregrabadas para que no
haya silencios. El navegador detecta cuándo hablas (VAD) y puedes **interrumpir**
(barge-in).

## Estructura

| Ruta | Contenido |
| --- | --- |
| `server/` | Webapp FastAPI + WebSocket + estáticos de la PWA (`server/web/`) |
| `tts/` | Servidores de Qwen3-TTS (`qwen_server.py`) y Seed-VC (`vc_server.py`) |
| `asr/` | Transcripción con faster-whisper (`transcribir.py`) |
| `cli/` | Voz para CLI (`hablar.py`) |
| `tools/` | Timbre CAM++, robotizador, extracción de audio y datasets |
| `deploy/` | Instalación, servicios systemd, `.env.example` y descarga de pesos |
| `assets/` | Referencia de voz y frases de relleno (los `.wav` no se versionan) |
| `certs/` | Certificados locales para HTTPS (las claves privadas no se versionan) |

## Requisitos

- GPU NVIDIA (probado en RTX 5070 Ti, 16 GB; CUDA 12.8)
- Linux o **WSL2** con `systemd` de usuario
- Python 3.12 (el instalador lo busca en el `PATH` o mediante `uv`)
- Unos 10 GB libres para los tres entornos y los pesos
- Una clave de OpenRouter (o cualquier API compatible con OpenAI)
- Para el móvil: `networkingMode=mirrored` y una CA local instalada en el móvil
- Opcional: `sox` (Qwen3-TTS lo usa para algunas utilidades de audio)

## Instalación

```bash
bash deploy/install.sh          # crea .venv, .venv-vc, .venv-tts y unidades systemd
$EDITOR .env                    # pon tu OPENROUTER_API_KEY y ajusta lo que quieras
.venv-tts/bin/python deploy/descargar_modelos.py
bash deploy/claptrap.sh on      # arranca TTS, Seed-VC y webapp
bash deploy/claptrap.sh estado  # 8760, 8757 y 8899 deben responder
```

Web en el PC: `https://localhost:8899`.

### Pesos que NO van en el repositorio

El repositorio ignora `models/` y `checkpoints/`. Después de instalar:

1. `deploy/descargar_modelos.py` descarga el Qwen3-TTS base y su tokenizer.
2. El **checkpoint afinado de tu voz** (no se publica) va en
   `models/qwen_ft/checkpoint-epoch-4/` (o apunta `CLAPTRAP_QWEN_CKPT` a tu ruta,
   o define `CLAPTRAP_HF_AFINADO` para bajarlo de tu HuggingFace privado).
3. El modelo Seed-VC afinado va en `models/seedvc/ft_model.pth` junto a su
   `config_dit_mel_seed_uvit_whisper_small_wavenet.yml`. Si vienes de otra
   instalación, copia también `checkpoints/` y `models/hf_home/` para no
   redescargar los modelos base.
4. Copia tu muestra de referencia en `assets/ref/` y tus frases de relleno en
   `assets/frases/` (los `.wav` están ignorados por git).

### Servicios

`deploy/install.sh` genera tres unidades systemd de usuario con la ruta real del
repo y las habilita:

| Servicio | Puerto | Entorno |
| --- | --- | --- |
| `claptrap-tts` | 8760 | `.venv-tts` (Qwen3-TTS) |
| `claptrap-vc` | 8757 | `.venv-vc` (Seed-VC) |
| `claptrap-web` | 8899 | `.venv` (FastAPI + HTTPS) |

Control diario:

```bash
bash deploy/claptrap.sh on
bash deploy/claptrap.sh off
bash deploy/claptrap.sh estado
bash deploy/claptrap.sh logs claptrap-web
```

## Hazte tu propia voz

1. Reúne **2-3 horas** de audio limpio de una sola persona (o 3-10 s para
   clonación zero-shot, con peor parecido).
2. Normaliza el dataset (mono, sin ruido, 24 kHz para Qwen3-TTS).
3. Afina Qwen3-TTS con tus datos y guarda el checkpoint en `models/qwen_ft/`.
4. Prepara una referencia de 3-10 s para Seed-VC en `assets/ref/`.
5. Genera tus frases de relleno en `assets/frases/` y ajusta `.env`.

No se publican datasets ni recetas con audio de terceros: la voz la pones tú y
debes tener permiso para usar la voz de otra persona.

## El móvil (HTTPS, PWA y red mirrored)

El micrófono del navegador solo funciona en HTTPS o en `localhost`. Para que el
móvil llegue a la WSL hace falta activar la red **mirrored**:

1. Crea o edita `C:\Users\<usuario>\.wslconfig`:

   ```ini
   [wsl2]
   networkingMode=mirrored
   ```

2. Ejecuta `wsl --shutdown` en Windows y vuelve a abrir la terminal WSL.
3. Permite el puerto 8899 en el firewall de Windows (PowerShell como admin):

   ```powershell
   New-NetFirewallRule -DisplayName "local-voice-agent (8899)" -Direction Inbound `
     -Protocol TCP -LocalPort 8899 -Action Allow -Profile Private,Domain
   ```

4. Instala en el móvil la CA que hayas generado, `certs/ca.crt`
   (instrucciones detalladas en `certs/README.md`).
5. Abre `https://<IP-del-PC>:8899`, acepta el certificado si hace falta y añade
   la PWA a la pantalla de inicio.

El repositorio no incluye certificados ni claves: genera los tuyos siguiendo
`certs/README.md` y pon la IP actual del PC en el SAN. Si cambias de red,
regenera el certificado; las claves privadas (`certs/*.key`) nunca se suben.
La webapp **no tiene login**: úsala solo en tu red local o VPN.

## Configuración

Toda la configuración vive en `.env` (plantilla en `deploy/.env.example`). Lo
importante:

- `OPENROUTER_API_KEY`: sin ella el LLM no responde.
- `CLAPTRAP_QWEN_CKPT`, `CLAPTRAP_VC_CKPT`, `CLAPTRAP_VC_CFG`, `CLAPTRAP_VC_REF`:
  rutas a los pesos y la referencia (relativas a la raíz del repo o absolutas).
- `CLAPTRAP_VC_STEPS=25` y `CLAPTRAP_VC_CFGRATE=1.0`: calidad/velocidad de Seed-VC.
- `CLAPTRAP_VC_VRAM_LIMIT=9500`: deja que Qwen y Seed-VC convivan; si se baja,
  Seed-VC interpreta que la GPU está ocupada y responde "en pausa".
- `CLAPTRAP_QWEN_REP=1.10`: evita bucles sin destrozar el timbre.
- `CLAPTRAP_ROOT`: opcional; por defecto la raíz del repositorio.

## Números (medidos en RTX 5070 Ti)

| Medida | Valor |
| --- | --- |
| ASR en caliente | ~0,18 s |
| Primer sonido (relleno) | ~0,6 s |
| Primera frase real | ~3,7 s |
| Generación TTS | RTF ~0,86-1,0 |
| Conversión de timbre | RTF ~0,11 |
| Dicción (Whisper) | 95-99 % |
| Similitud de timbre (CAM++) | ~0,85 en frase larga |

## Estado y limitaciones

- Es **semiduplex** (no te escucha mientras habla, aunque puedes interrumpir).
- Sin emociones: el TTS no cambia de tono según el contexto.
- En respuestas muy largas puede haber huecos.
- Pensado para español y para WSL2/Linux; el CLI usa audio de Pulse/WSLg.

## Aviso legal

- El **código** va bajo la licencia MIT de `LICENSE`, con su apéndice
  **"what this license does NOT cover"**: no cubre modelos de voz, checkpoints,
  datasets ni material de terceros.
- **No** se incluyen ni se distribuyen voces, modelos afinados, datasets ni
  material con copyright de terceros.
- El contenido sintético debe identificarse como generado por IA cuando
  corresponda (Reglamento de IA de la UE, art. 50). Uso responsable.
- Si generas audio con la voz de una persona real necesitas **su permiso**.
- Los nombres de personajes o juegos mencionados pertenecen a sus respectivos
  titulares y se citan solo como referencia.

## Versionado

Este proyecto sigue [SemVer](https://semver.org/lang/es/). La versión actual
está en [`VERSION`](VERSION), los cambios en [`CHANGELOG.md`](CHANGELOG.md) y
las reglas en [`VERSIONING.md`](VERSIONING.md).
