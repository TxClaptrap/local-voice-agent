# Changelog

Todos los cambios relevantes de `local-voice-agent` se documentan aquí.
Formato basado en [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/)
y versionado [SemVer](https://semver.org/lang/es/).

## [Unreleased]

### Added
- Filtro de alucinaciones de Whisper en `motor.transcribir_audio`
  (`es_alucinacion`: "Suscríbete al canal", "Gracias por ver el vídeo",
  "Subtítulos...", "Amara.org", etc.); tests en `tests/test_alucinaciones.py`.
- Pre-grabado continuo en manos libres (`crearPregrabador`/`reiniciarPregrabador`,
  buffer de 3 s sobre el micro del VAD) para no perder el inicio de las frases.
- `umbralRuido` (calibración de ruido) y `esTransicionRellenoReal` en
  `server/web/logica.js`; tests en `tests/test_logica_cliente.cjs`.
- Accesos directos de Windows: `deploy/windows/iniciar.bat`, `parar.bat`,
  `instalar_accesos.ps1` e `instalar_accesos.sh` copian lanzadores a
  `C:\Claptrap\proyectos\local-voice-agent\` y crean en el escritorio
  "Iniciar Claptrap Voz" y "Parar Claptrap Voz" (via `wsl.exe`). No tocan el
  arranque de Windows.
- `CLAPTRAP_MAX_RELLENOS=3` y frases de relleno largas (2,7-3,7 s) en
  `tools/gen_frases_relleno.py`; `Relleno` prefiere las de >= 2 s.
- `pareceVoz`, `debeIniciarGrabacion` y `pareceEco` en `server/web/logica.js`
  (VAD por bandas de voz y filtro de eco por texto), con tests Node.
- Fase B: Qwen3-TTS servido con vLLM-Omni 0.34.0 (`vllm==0.34.0` + torch
  2.14 cu130) en `.venv-vllm`; `deploy/vllm_qwen3_tts.yaml` con temp 0.6,
  repetition_penalty 1.10 y VRAM 0.45/0.20; `agent-tts.service` en 8760.
- `CLAPTRAP_QWEN_BACKEND=vllm|legacy` en `server/motor.py` (OpenAI
  `/v1/audio/speech` o `tts/qwen_server.py` legacy); precalentado hasta 180 s.
- Unidad `agent-tts-legacy.service` (sin habilitar) para volver al servidor
  Qwen antiguo sin tocar `agent-tts.service`.
- `tools/gen_frases_relleno.py` y `tools/gen_backchannels.py` usan el backend
  de Qwen configurado.
- Fase A1 backchannels: `tools/gen_backchannels.py` genera 6 sonidos cortos
  (0.31-0.58 s) con Qwen + Seed-VC y los valida con Whisper; el cliente los
  pide a `/api/backchannels` y los dispara tras 1.5 s de voz continua sin el
  asistente hablando, sin repetir el anterior.
- Fase A2 endpointing semántico: petición `parcial` por WebSocket (Whisper con
  `rapido=True`, beam 1 y sin VAD); el cliente pide el parcial a los 350 ms de
  silencio, cierra a los 500 ms si la frase está acabada y espera hasta 1.5 s
  si termina en conector.
- Fase A3 buffer de arranque: el servidor marca `origen` (`relleno`/`real`) y
  `duracion`; el cliente reproduce rellenos al momento y suelta el primer trozo
  real en cuanto llega. El servidor para de mandar rellenos al primer real (o al
  aviso `reales` del cliente) y encadena como maximo 2 frases largas.
- Fase A4 banco de pruebas `tests/bench_ws.py` (10 turnos por WebSocket,
  latencia por mensaje, huecos simulados, cortes y barge-in) y pruebas Node
  (`tests/test_logica_cliente.cjs`) y Python (`tests/test_*.py`).
- `asr/transcribir.py` acepta `rapido=True` para transcripciones parciales.

### Changed
- Buffer y rellenos: el cliente suelta con 2 trozos o 1 de >= 2,5 s; el servidor
  sigue mandando rellenos (max 3, frases largas) hasta el aviso `reales` del
  cliente; al pasar a real se hace un fade de volumen de 240 ms en vez de corte
  seco. Banco: 0 huecos >300 ms en 10/10, primera frase real 2,2-4,8 s (media
  ~3,5 s), barge-in ~1 ms y 0 audios.
- VAD y captura: calibracion de ruido (0,010-0,030), ratio de formantes
  250-1200 Hz vs 4-8 kHz >= 0,9, ratio voz/agudos >= 0,7, 220 ms sostenidos
  (300 ms si habla el asistente), umbral hablando 0,045; el turno se mantiene
  con RMS aunque la banda no dé voz; `getUserMedia` con fallback `{audio:true}`.
- ASR: `vad_filter=False` y `condition_on_previous_text=False` en
  `asr/transcribir.py`; Whisper ya no recorta mitades de frase.
- Buffer y rellenos: el cliente suelta el primer real al momento (antes 2
  trozos/7,5 s) y el servidor corta los rellenos al primer real (max 2 frases
  largas). Banco: primera frase real 2,6-4,7 s, 1-2 rellenos por turno del
  turno, 0 huecos >300 ms en 10/10.
- Endpointing y VAD: pausas de 900 ms (frase con puntuacion), 1300 ms (sin
  puntuacion o sin texto) y 1800 ms (conector); umbral hablando 0,075 y 480 ms
  sostenidos si habla el asistente; el aviso de error no se muestra mientras
  estas grabando o hablando.
- `deploy/install.sh` crea también `.venv-vllm` (vLLM-Omni con uv/cu130);
  `deploy/agent.sh` lanza vLLM en el fallback sin systemd y espera hasta 300 s.
- Modelo por defecto `deepseek/deepseek-v4.1-flash-1214` (antes
  `deepseek/deepseek-v4.1-flash-1017`) en `server/motor.py`,
  `deploy/.env.example` y `.env` local.
- Service worker `voicechat-v7` por cambio de `app.js` (luego v9).

### Fixed
- Whisper con su VAD interno eliminaba hasta 2,89 s de 3,35 s de un turno y
  devolvia frases a medias; ahora transcribe el audio entero y el filtro de
  alucinaciones descarta "Suscríbete al canal!" en toses.
- El MediaRecorder arrancaba despues de confirmar voz (se perdian 220-480 ms);
  ahora se reutiliza el pre-grabado continuo del micro del VAD.
- Frases cortadas a mitad: el turno ya no se cierra por frames donde la banda
  no parece voz mientras haya RMS; pausas de 900/1300/1800 ms y calibracion de
  ruido.
- El relleno se cortaba en seco al llegar el primer real; ahora se desvanece
  con un fade de 240 ms y los rellenos no iniciados se descartan.
- Service worker `voicechat-v11` por cambios en `app.js`, `logica.js` y `sw.js`.
- Tests de backchannels independientes de los `.wav` locales (el test crea un
  wav temporal); `deploy/agent.sh` comprueba puertos con `ss` (o `timeout` con
  `/dev/tcp`) para no colgarse en WSL al parar los servicios.
- Toses y respiraciones fuertes ya no disparan el VAD ni el mensaje "No te he
  oido nada": el VAD exige voz sostenida en banda 250-3500 Hz y un ratio minimo
  frente a agudos; Whisper ya no recibe audios de 0,5-0,7 s de ruido.
- Las pausas a mitad de frase ya no cortan el turno: si el parcial no termina en
  puntuacion se espera 1,3 s (1,8 s con conector) y se ignora el error de un
  turno viejo mientras hablas.
- Eco por altavoz: los parciales que coinciden (>=70 % de palabras) con el
  texto que esta diciendo el asistente se descartan sin enviar el turno.
- Service worker `voicechat-v9` por cambios en `app.js`, `logica.js` y `sw.js`.
- El servidor web precarga Whisper al arrancar (con una transcripción real) y
  el primer relleno sale a los 0.25 s: primer sonido 0.38-0.43 s y ASR caliente
  0.12-0.16 s.
- Cola de audio sin huecos >300 ms en 10/10 turnos de banco (antes 7/10).
- Solapamiento de audio: callbacks `onended/onerror` de audios viejos ya no
  pisan el `audio` actual; se desenchufan al parar y se resetea `currentTime`.

## [0.1.0] - 2026-12-30

### Added
- Estructura inicial del repositorio: `tts/`, `server/`, `asr/`, `cli/`,
  `tools/`, `certs/`, `deploy/` y `assets/`.
- Scripts de despliegue `deploy/install.sh`, `deploy/agent.sh`,
  `deploy/descargar_modelos.py`, `deploy/parche_seed_vc.py` y unidades systemd
  de usuario.
- Licencia MIT con apéndice de exclusiones y avisos legales en el README.
- README con requisitos, instalación, móvil con `networkingMode=mirrored`,
  guía para hacerse tu propia voz, números medidos y versionado.

### Changed
- `install.sh` detecta Python 3.12 también desde `uv`, fija versiones
  verificadas (torch/torchaudio/torchvision cu128, transformers, torchcodec,
  av, webapp, nvidia-cublas/cudnn) e instala las dependencias de seed-vc.
- `vc_server.py` y `qwen_server.py` resuelven la raíz del repo y sus pesos
  desde `Path(__file__)` o `CLAPTRAP_ROOT`; `.env` se carga sin `override=True`.
- `vc_server.py` precalienta con una conversión real al arrancar e ignora
  conexiones de sonda vacías.
- `motor.py` importa `asr/transcribir.py` y `cli/hablar.py` desde sus carpetas,
  busca las frases en `assets/frases` y no devuelve edge-tts en crudo como
  fallback de la voz entrenada.
- `asr/transcribir.py` precarga las `.so` de CUDA 12 en Linux.
- `hablar.py` arranca el servidor VC de Linux (`.venv-vc/bin/python`).
- Herramientas (`timbre.py`, `robotizar.py`, `build_dataset_game.py`) sin
  rutas absolutas de Windows.

### Fixed
- Seed-VC 0.4.3 con `huggingface-hub` 2.x (parche BigVGAN).
- `faster-whisper` con PyAV 19 (`av==18.1.1`).
- ASR en GPU en Linux: librerías CUDA 12 de CTranslate2 instaladas y precargadas.
- Fallback de voz genérica cuando fallaba la voz entrenada.

### Security
- Repositorio saneado: sin claves, `.env`, pesos, datasets, wavs de voz, IPs
  privadas, certificados locales ni rutas personales.

[Unreleased]: https://github.com/TxClaptrap/local-voice-agent/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/TxClaptrap/local-voice-agent/releases/tag/v0.1.0
