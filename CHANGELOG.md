# Changelog

Todos los cambios relevantes de `local-voice-agent` se documentan aquí.
Formato basado en [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/)
y versionado [SemVer](https://semver.org/lang/es/).

## [Unreleased]

### Added
- Fase A1 backchannels: `tools/gen_backchannels.py` genera 6 sonidos cortos
  (0.31-0.58 s) con Qwen + Seed-VC y los valida con Whisper; el cliente los
  pide a `/api/backchannels` y los dispara tras 1.5 s de voz continua sin el
  asistente hablando, sin repetir el anterior.
- Fase A2 endpointing semántico: petición `parcial` por WebSocket (Whisper con
  `rapido=True`, beam 1 y sin VAD); el cliente pide el parcial a los 350 ms de
  silencio, cierra a los 500 ms si la frase está acabada y espera hasta 1.5 s
  si termina en conector.
- Fase A3 buffer de arranque: el servidor marca `origen` (`relleno`/`real`) y
  `duracion`; mantiene rellenos hasta tener 2 reales y 7.5 s de colchón. El
  cliente reproduce rellenos al momento y retiene los reales hasta 2 trozos y
  7.5 s (o `fin`).
- Fase A4 banco de pruebas `tests/bench_ws.py` (10 turnos por WebSocket,
  latencia por mensaje, huecos simulados, cortes y barge-in) y pruebas Node
  (`tests/test_logica_cliente.cjs`) y Python (`tests/test_*.py`).
- `asr/transcribir.py` acepta `rapido=True` para transcripciones parciales.

### Changed
- Modelo por defecto `deepseek/deepseek-v4.1-flash-1214` (antes
  `deepseek/deepseek-v4.1-flash-1017`) en `server/motor.py`,
  `deploy/.env.example` y `.env` local.
- Service worker `voicechat-v7` por cambio de `app.js`.

### Fixed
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
