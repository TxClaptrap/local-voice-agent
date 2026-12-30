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
      -> TTS clonado (Qwen3-TTS afinado con vLLM-Omni, puerto 8760)
      -> conversión de timbre (Seed-VC, puerto 8757)
      -> wav al navegador (PWA, HTTPS en el puerto 8899)
```

Mientras el modelo piensa, suenan **frases de relleno** pregrabadas y largas
(1-2 frases, 3 como maximo) que se desvanecen con un fade al llegar la respuesta
real. El navegador detecta cuando hablas con un VAD por bandas de voz (formantes
250-1200 Hz frente a agudos 4-8 kHz, calibrado al ruido ambiente, ignora toses
y respiraciones), pre-graba el micro en continuo para no perder el inicio de las
frases, espera a que termines y puedes **interrumpir** (barge-in). Whisper
transcribe sin su VAD interno y se filtran las alucinaciones tipicas.

## Estructura

| Ruta | Contenido |
| --- | --- |
| `server/` | Webapp FastAPI + WebSocket + estáticos de la PWA (`server/web/`) |
| `tts/` | Seed-VC (`vc_server.py`) y Qwen3-TTS legacy (`qwen_server.py`); vLLM-Omni se sirve desde `deploy/services/agent-tts.service` con `deploy/vllm_qwen3_tts.yaml` |
| `asr/` | Transcripción con faster-whisper (`transcribir.py`) |
| `cli/` | Voz para CLI (`hablar.py`) |
| `tools/` | Timbre CAM++, robotizador, extracción de audio y datasets |
| `deploy/` | Instalación, servicios systemd, `.env.example`, lanzadores de Windows (`deploy/windows/`) y descarga de pesos |
| `assets/` | Referencia de voz y frases de relleno (los `.wav` no se versionan) |
| `certs/` | Certificados locales para HTTPS (las claves privadas no se versionan) |

## Requisitos

- GPU NVIDIA (probado en RTX 5070 Ti, 16 GB: CUDA 12.8 para Seed-VC y CUDA 13.0 para vLLM-Omni)
- Linux o **WSL2** con `systemd` de usuario
- Python 3.12 y `uv` (para `.venv-vllm`)
- Unos 20 GB libres para los cuatro entornos (`.venv-vllm` ~9,3 GB) y los pesos
- Una clave de OpenRouter (o cualquier API compatible con OpenAI)
- Para el móvil: `networkingMode=mirrored` y una CA local instalada en el móvil
- Opcional: `sox` (Qwen3-TTS lo usa para algunas utilidades de audio)

## Instalación

```bash
bash deploy/install.sh          # crea .venv, .venv-vc, .venv-tts, .venv-vllm y unidades systemd
$EDITOR .env                    # pon tu OPENROUTER_API_KEY y ajusta lo que quieras
.venv-tts/bin/python deploy/descargar_modelos.py
bash deploy/agent.sh on      # arranca TTS, Seed-VC y webapp
bash deploy/agent.sh estado  # 8760, 8757 y 8899 deben responder
```

Web en el PC: `https://localhost:8899`.

El TTS por defecto es vLLM-Omni (`CLAPTRAP_QWEN_BACKEND=vllm`). El servidor
antiguo `tts/qwen_server.py` se conserva como fallback: pon
`CLAPTRAP_QWEN_BACKEND=legacy`, desactiva `agent-tts` y activa la unidad
`agent-tts-legacy` (el instalador la deja instalada pero no habilitada).
vLLM-Omni es Linux/CUDA: para macOS/Apple Silicon usa `legacy` o evalúa MLX/MPS.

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
| `agent-tts` | 8760 | `.venv-vllm` (Qwen3-TTS con vLLM-Omni; fallback `.venv-tts`) |
| `agent-vc` | 8757 | `.venv-vc` (Seed-VC) |
| `agent-web` | 8899 | `.venv` (FastAPI + HTTPS) |

Control diario:

```bash
bash deploy/agent.sh on
bash deploy/agent.sh off
bash deploy/agent.sh estado
bash deploy/agent.sh logs agent-web
```

### Accesos directos en Windows (opcional)

Desde WSL, `bash deploy/windows/instalar_accesos.sh` copia dos lanzadores a
`C:\Claptrap\proyectos\local-voice-agent\` y crea en el escritorio de Windows
**Iniciar Claptrap Voz** y **Parar Claptrap Voz**. Llaman a `wsl.exe` y ejecutan
`deploy/agent.sh on|off`; el de iniciar avisa si algun servicio no responde.
No se anade nada al arranque de Windows: los servicios solo arrancan cuando
pulsas el acceso directo.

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
- `CLAPTRAP_QWEN_REP=1.10`, `CLAPTRAP_QWEN_TEMP=0.6`: sampling del TTS (no cambiar sin medir timbre/dicción).
- `CLAPTRAP_QWEN_BACKEND=vllm|legacy`: vLLM-Omni en `/v1/audio/speech` o el servidor antiguo `/tts`.
- `CLAPTRAP_QWEN_SPEAKER=claptrap`, `CLAPTRAP_QWEN_LANGUAGE=Spanish`: hablante e idioma del checkpoint.
- `CLAPTRAP_MAX_RELLENOS=3`: maximo de frases de relleno largas encadenadas por turno.
- `CLAPTRAP_ROOT`: opcional; por defecto la raíz del repositorio.

## Números (medidos en RTX 5070 Ti)

| Medida | Valor |
| --- | --- |
| ASR en caliente | 0,12-0,14 s |
| Primer sonido (relleno) | 0,38-0,42 s |
| Primera frase real (mensaje) | 2,2-4,8 s (media ~3,5 s) |
| Primera frase real sonando | 2,2-4,8 s (2 trozos o 1 de >=2,5 s) |
| Rellenos por turno | 1-2 frases largas (2,7-3,7 s), max 3 |
| Generación TTS (vLLM-Omni) | RTF ~0,16 (legacy ~0,92) |
| Conversión de timbre (Seed-VC) | RTF ~0,11 |
| Huecos >300 ms | 0/10 turnos de banco |
| Barge-in (servidor) | ~1 ms, 0 audios tras el fin |
| Dicción (Whisper, frase controlada) | 100 % |
| Similitud de timbre (CAM++) | 0,819 en 3 frases fijas (igual que antes); 0,85-0,89 en reales; 0,893 en 12 s |

## Estado y limitaciones

- Es **semiduplex** (no te escucha mientras habla, aunque puedes interrumpir).
- Sin emociones: el TTS no cambia de tono según el contexto.
- El cliente suelta el audio real con 2 trozos o 1 de >= 2,5 s (o al `fin`); el
  servidor encadena hasta 3 frases de relleno largas (2,7-3,7 s) y para cuando
  el cliente avisa de que ya reproduce reales. Al pasar de relleno a real se
  hace un fade de 240 ms en vez de cortar en seco.
- Captura en manos libres: el micro del VAD se pre-graba en continuo (buffer de
  3 s) y se reutiliza al detectar voz, asi no se pierden los primeros 220-300
  ms; `getUserMedia` reintenta con `{audio:true}` si fallan las restricciones.
- VAD por bandas: ratio de formantes 250-1200 Hz frente a agudos 4-8 kHz >= 0,9,
  ratio voz/agudos >= 0,7, calibracion de ruido entre 0,010 y 0,030, 220 ms
  sostenidos (300 ms si habla el asistente) y pausas de 900 ms (frase con
  puntuacion), 1300 ms (sin puntuacion o sin texto) y 1800 ms (conector). Una
  vez grabando, el turno se mantiene con RMS aunque la banda no dé voz, para no
  cortar frases a mitad. Los parciales que coinciden con el texto del asistente
  se descartan como eco.
- ASR sin VAD interno (`vad_filter=False`, `condition_on_previous_text=False`) y
  filtro de alucinaciones tipicas de Whisper ("Suscríbete al canal", "Gracias
  por ver el vídeo", "Subtítulos...", etc.).
- Sin auriculares el navegador pide `echoCancellation` y `noiseSuppression` y el
  umbral de barge-in es 0,045; sigue siendo la parte menos garantizable en
  altavoces muy altos o dispositivos con mal AEC: si se autointerrumpe, baja el
  volumen o usa auriculares. Si el micro del movil no abre sin auriculares,
  prueba a recargar la PWA (SW v11) o revisar permisos/enrutamiento de audio.
- Pensado para español y para Linux/WSL2; vLLM-Omni requiere CUDA. El CLI usa
  audio de Pulse/WSLg. En Mac Studio habrá que usar `legacy` o MLX/MPS y
  `launchd` en lugar de `systemd`.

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
