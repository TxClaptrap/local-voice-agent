# Changelog

Todos los cambios relevantes de `local-voice-agent` se documentan aquí.
Formato basado en [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/)
y versionado [SemVer](https://semver.org/lang/es/).

## [Unreleased]

### Fixed
- El servidor web precarga Whisper al arrancar para que el primer turno tras
  un reinicio no pague la carga del modelo ASR (~2-3 s).

## [0.1.0] - 2026-12-30

### Added
- Estructura inicial del repositorio: `tts/`, `server/`, `asr/`, `cli/`,
  `tools/`, `certs/`, `deploy/` y `assets/`.
- Scripts de despliegue `deploy/install.sh`, `deploy/claptrap.sh`,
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
