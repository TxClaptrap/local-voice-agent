#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Servidor de conversion de voz local (Seed-VC).

Se ejecuta con el Python del entorno de conversion:

    .venv-vc/bin/python tts/vc_server.py

Carga el modelo bajo demanda y lo libera solo cuando:
  - lleva N minutos sin usarse (auto-descanso, por defecto 10 min), o
  - detecta que otro programa usa mucha GPU (juego, render, encoding...) porque
    la VRAM ajena supera el limite.

Protocolo: una linea JSON por peticion en 127.0.0.1:8757
    -> {"source": "...", "out": "...", "target": "...opcional..."}
    <- {"ok": true, "out": "..."}  |  {"ok": false, "error": "..."}
"""

import argparse
import gc
import json
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

RAIZ = Path(os.environ.get("CLAPTRAP_ROOT") or Path(__file__).resolve().parents[1]).expanduser()
BASE = str(RAIZ)
_BIN = os.path.join(BASE, "bin")
if os.path.isdir(_BIN):
    os.environ["PATH"] = _BIN + os.pathsep + os.environ.get("PATH", "")

# Cargamos .env sin pisar el entorno: con systemd las variables llegan por
# EnvironmentFile y las del proceso mandan.
try:
    from dotenv import load_dotenv

    load_dotenv(os.path.join(BASE, ".env"), override=False)
except Exception:  # noqa: BLE001
    pass

import numpy as np  # noqa: E402
import torch  # noqa: E402
import torchaudio  # noqa: E402
import librosa  # noqa: E402
import soundfile as sf  # noqa: E402

import seed_vc.inference as inf  # noqa: E402

DEVICE = inf.device

PTH_POR_DEFECTO = str(RAIZ / "models" / "seedvc" / "ft_model.pth")
CFG_POR_DEFECTO = str(RAIZ / "models" / "seedvc" / "config_dit_mel_seed_uvit_whisper_small_wavenet.yml")
REF_POR_DEFECTO = str(RAIZ / "assets" / "ref" / "claptrap_ref.wav")
PUERTO_POR_DEFECTO = 8757


def _ruta(valor: str | None, defecto: str) -> str:
    ruta = Path(valor).expanduser() if valor else Path(defecto)
    if not ruta.is_absolute():
        ruta = RAIZ / ruta
    return str(ruta)


# ---------------------------------------------------------------------------
#  Deteccion de "la GPU esta ocupada por otro" (juego, render, etc.)
# ---------------------------------------------------------------------------
def _steam_juego_activo() -> bool:
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
            valor, _ = winreg.QueryValueEx(k, "RunningAppID")
            return int(valor) != 0
    except Exception:  # noqa: BLE001
        return False


def _vram_de_otros_mb() -> int:
    """VRAM usada por procesos que NO somos nosotros (MiB). -1 si no se sabe."""
    try:
        total = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=8).stdout.strip()
        usada = int(total.splitlines()[0])
        apps = subprocess.run(
            ["nvidia-smi", "--query-compute-apps=pid,used_memory",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=8).stdout.strip()
        mia = 0
        for linea in apps.splitlines():
            partes = [p.strip() for p in linea.split(",")]
            if len(partes) == 2 and partes[0] == str(os.getpid()):
                mia = int(partes[1])
        return max(0, usada - mia)
    except Exception:  # noqa: BLE001
        return -1


class Conversor:
    def __init__(self, ckpt, cfg, diffusion_steps=50, inference_cfg_rate=0.7,
                 auto_f0_adjust=True, semi_tone_shift=0.0, length_adjust=1.0, mix=1.0):
        self.args = SimpleNamespace(
            fp16=True, f0_condition=False, checkpoint=ckpt, config=cfg,
            diffusion_steps=diffusion_steps, length_adjust=length_adjust,
            inference_cfg_rate=inference_cfg_rate, semi_tone_shift=semi_tone_shift,
            auto_f0_adjust=auto_f0_adjust, mix=mix, source="", target="", output="",
        )
        self.cargado = False
        self.lock = threading.Lock()

    def cargar(self):
        with self.lock:
            if self.cargado:
                return
            print("[vc] cargando modelos en la GPU...", flush=True)
            (self.model, self.semantic_fn, self.f0_fn, self.vocoder_fn,
             self.campplus, self.mel_fn, self.mel_fn_args) = inf.load_models(self.args)
            self.cargado = True
            print("[vc] modelos cargados. Listo.", flush=True)

    def descargar(self):
        with self.lock:
            if not self.cargado:
                return
            for attr in ("model", "semantic_fn", "f0_fn", "vocoder_fn",
                         "campplus", "mel_fn", "mel_fn_args"):
                if hasattr(self, attr):
                    delattr(self, attr)
            self.cargado = False
            self._cache_ref = {}
            gc.collect()
            try:
                torch.cuda.empty_cache()
            except Exception:  # noqa: BLE001
                pass
            print("[vc] VRAM liberada (auto-descanso).", flush=True)

    def convertir(self, source: str, target: str, out_path: str,
                  steps: int | None = None, cfg_rate: float | None = None,
                  mix: float | None = None) -> str:
        # El candado cubre toda la conversion: asi el vigia no libera los modelos
        # mientras estamos trabajando.
        with self.lock:
            return self._convertir(source, target, out_path, steps, cfg_rate, mix)

    @torch.no_grad()
    def _preparar_ref(self, target: str, sr0: int, a) -> dict:
        """Calcula y cachea las features de la referencia (por fichero y fecha)."""
        try:
            clave = (str(target), os.path.getmtime(target))
        except OSError:
            clave = (str(target), 0.0)
        cache = getattr(self, "_cache_ref", None)
        if cache is None:
            cache = self._cache_ref = {}
        if clave in cache:
            return cache[clave]

        sr = 22050
        ref = librosa.load(target, sr=sr0)[0]
        ref_t = torch.tensor(ref[:sr * 25]).unsqueeze(0).float().to(DEVICE)
        ori16 = torchaudio.functional.resample(ref_t, sr, 16000)
        S_ori = self.semantic_fn(ori16)
        mel2 = self.mel_fn(ref_t.float())
        target2_lengths = torch.LongTensor([mel2.size(2)]).to(mel2.device)
        feat2 = torchaudio.compliance.kaldi.fbank(ori16, num_mel_bins=80, dither=0,
                                                  sample_frequency=16000)
        feat2 = feat2 - feat2.mean(dim=0, keepdim=True)
        style2 = self.campplus(feat2.unsqueeze(0))
        prompt_condition, _, _, _, _ = self.model.length_regulator(
            S_ori, ylens=target2_lengths, n_quantizers=3, f0=None)

        datos = {"mel2": mel2, "style2": style2, "prompt_condition": prompt_condition}
        cache.clear()
        cache[clave] = datos
        print("[vc] referencia preparada y cacheada", flush=True)
        return datos

    @torch.no_grad()
    def _convertir(self, source: str, target: str, out_path: str,
                   steps: int | None = None, cfg_rate: float | None = None,
                   mix: float | None = None) -> str:
        a = self.args
        steps = a.diffusion_steps if steps is None else steps
        cfg_rate = a.inference_cfg_rate if cfg_rate is None else cfg_rate
        mix = a.mix if mix is None else mix
        sr0 = self.mel_fn_args["sampling_rate"]
        src = librosa.load(source, sr=sr0)[0]
        sr = 22050
        hop_length = 256
        max_context_window = sr // hop_length * 30
        overlap_frame_len = 16
        overlap_wave_len = overlap_frame_len * hop_length

        src_t = torch.tensor(src).unsqueeze(0).float().to(DEVICE)
        # Todo lo que depende de la referencia se calcula UNA vez y se cachea:
        # antes se recalculaba en cada frase (~2-3 s tirados por llamada).
        refdatos = self._preparar_ref(target, sr0, a)

        conv16 = torchaudio.functional.resample(src_t, sr, 16000)
        if conv16.size(-1) <= 16000 * 30:
            S_alt = self.semantic_fn(conv16)
        else:
            S_alt_list, buffer, traversed = [], None, 0
            while traversed < conv16.size(-1):
                if buffer is None:
                    chunk = conv16[:, traversed:traversed + 16000 * 30]
                else:
                    chunk = torch.cat([buffer, conv16[:, traversed:traversed + 16000 * 25]], dim=-1)
                s = self.semantic_fn(chunk)
                S_alt_list.append(s if traversed == 0 else s[:, 50 * 5:])
                buffer = chunk[:, -16000 * 5:]
                traversed += 30 * 16000 if traversed == 0 else chunk.size(-1) - 16000 * 5
            S_alt = torch.cat(S_alt_list, dim=1)

        mel = self.mel_fn(src_t.float())
        target_lengths = torch.LongTensor([int(mel.size(2) * a.length_adjust)]).to(mel.device)

        mel2 = refdatos["mel2"]
        style2 = refdatos["style2"]
        prompt_condition = refdatos["prompt_condition"]

        cond, _, _, _, _ = self.model.length_regulator(S_alt, ylens=target_lengths,
                                                       n_quantizers=3, f0=None)
        max_source_window = max_context_window - mel2.size(2)
        processed, chunks, previous = 0, [], None
        while processed < cond.size(1):
            chunk_cond = cond[:, processed:processed + max_source_window]
            is_last = processed + max_source_window >= cond.size(1)
            cat_condition = torch.cat([prompt_condition, chunk_cond], dim=1)
            with torch.autocast(device_type=DEVICE.type, dtype=torch.float16):
                vc_target = self.model.cfm.inference(
                    cat_condition, torch.LongTensor([cat_condition.size(1)]).to(mel2.device),
                    mel2, style2, None, steps,
                    inference_cfg_rate=cfg_rate)
                vc_target = vc_target[:, :, mel2.size(-1):]
            vc_wave = self.vocoder_fn(vc_target.float()).squeeze()[None, :]
            if processed == 0:
                if is_last:
                    chunks.append(vc_wave[0].cpu().numpy())
                    break
                chunks.append(vc_wave[0, :-overlap_wave_len].cpu().numpy())
                previous = vc_wave[0, -overlap_wave_len:]
                processed += vc_target.size(2) - overlap_frame_len
            elif is_last:
                chunks.append(inf.crossfade(previous.cpu().numpy(), vc_wave[0].cpu().numpy(),
                                            overlap_wave_len))
                processed += vc_target.size(2) - overlap_frame_len
                break
            else:
                chunks.append(inf.crossfade(previous.cpu().numpy(),
                                            vc_wave[0, :-overlap_wave_len].cpu().numpy(),
                                            overlap_wave_len))
                previous = vc_wave[0, -overlap_wave_len:]
                processed += vc_target.size(2) - overlap_frame_len
        onda = np.concatenate(chunks)
        if mix < 1.0:
            # Mezcla con el origen (TTS limpio): menos "robot" y mejor pronunciacion.
            src_np = np.asarray(src, dtype=np.float32)
            n = min(len(onda), len(src_np))
            onda = (mix * onda[:n] + (1.0 - mix) * src_np[:n]).astype(np.float32)
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        sf.write(out_path, onda, sr)
        return out_path


def _gpu_ocupada(limite_mb: int) -> bool:
    """True si OTRO programa esta usando bastante GPU (juego, render, encoding...).

    La regla por defecto es solo la de VRAM ajena: es simple y cubre cualquier
    uso intensivo. La deteccion de Steam queda como aviso temprano OPCIONAL
    (CLAPTRAP_VC_STEAM=1), desactivada por defecto."""
    if os.environ.get("CLAPTRAP_VC_STEAM", "0") == "1" and _steam_juego_activo():
        return True
    otros = _vram_de_otros_mb()
    return otros >= 0 and otros > limite_mb


def vigilar(conv: Conversor, idle_seg: int, limite_mb: int,
            ultimo: dict, parar: threading.Event) -> None:
    """Hilo de fondo: libera la VRAM si hay inactividad o una GPU muy cargada."""
    while not parar.wait(20):
        quieto = time.time() - ultimo["t"]
        if conv.cargado and quieto > idle_seg:
            print(f"[vc] {int(quieto)}s sin uso -> auto-descanso.", flush=True)
            conv.descargar()
        elif conv.cargado and _gpu_ocupada(limite_mb):
            print("[vc] GPU ocupada por otro programa -> libero VRAM.", flush=True)
            conv.descargar()


def servir(conv: Conversor, ref: str, puerto: int, limite_mb: int, ultimo: dict) -> None:
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", puerto))
    srv.listen(4)
    print(f"[vc] escuchando en 127.0.0.1:{puerto}", flush=True)
    while True:
        try:
            conn, _ = srv.accept()
        except OSError:
            continue
        try:
            datos = b""
            while not datos.endswith(b"\n"):
                trozo = conn.recv(4096)
                if not trozo:
                    break
                datos += trozo
            pet = json.loads(datos.decode("utf-8").strip() or "{}")
            if not isinstance(pet, dict) or not pet:
                # Conexion de sonda (p. ej. deploy/claptrap.sh estado): no es una peticion.
                conn.close()
                continue
            if pet.get("ping"):
                resp = {"ok": True, "cargado": conv.cargado}
            elif pet.get("cargar"):
                # Precalentado: deja el modelo en la GPU sin sintetizar nada.
                ultimo["t"] = time.time()
                conv.cargar()
                ultimo["t"] = time.time()
                resp = {"ok": True, "cargado": conv.cargado}
            elif pet.get("descargar"):
                conv.descargar()
                resp = {"ok": True}
            elif _gpu_ocupada(limite_mb):
                # No cargamos el modelo mientras haya un juego a tope de GPU.
                resp = {"ok": False, "error": "servidor en pausa (GPU ocupada por un juego)"}
            else:
                origen, salida = pet.get("source"), pet.get("out")
                destino = pet.get("target") or ref
                # Marcamos actividad ANTES de cargar/convertir, para que el hilo
                # vigilante no libere los modelos a mitad de la conversion.
                ultimo["t"] = time.time()
                t0 = time.time()
                conv.cargar()
                conv.convertir(origen, destino, salida,
                               steps=pet.get("steps"),
                               cfg_rate=pet.get("cfg_rate"),
                               mix=pet.get("mix"))
                ultimo["t"] = time.time()
                resp = {"ok": True, "out": salida, "seg": round(time.time() - t0, 2)}
        except Exception as e:  # noqa: BLE001
            import traceback
            traceback.print_exc()
            resp = {"ok": False, "error": str(e)}
        try:
            conn.sendall((json.dumps(resp) + "\n").encode("utf-8"))
        except OSError:
            pass
        finally:
            conn.close()


def main() -> int:
    ap = argparse.ArgumentParser(description="Servidor de voz Claptrap (Seed-VC).")
    ap.add_argument("--checkpoint", default=_ruta(os.environ.get("CLAPTRAP_VC_CKPT"), PTH_POR_DEFECTO))
    ap.add_argument("--config", default=_ruta(os.environ.get("CLAPTRAP_VC_CFG"), CFG_POR_DEFECTO))
    ap.add_argument("--ref", default=_ruta(os.environ.get("CLAPTRAP_VC_REF"), REF_POR_DEFECTO))
    ap.add_argument("--port", type=int, default=int(os.environ.get("CLAPTRAP_VC_PORT", PUERTO_POR_DEFECTO)))
    ap.add_argument("--steps", type=int, default=int(os.environ.get("CLAPTRAP_VC_STEPS", "50")))
    ap.add_argument("--cfg-rate", type=float, default=float(os.environ.get("CLAPTRAP_VC_CFGRATE", "0.7")))
    ap.add_argument("--pitch", type=float, default=float(os.environ.get("CLAPTRAP_VC_PITCH", "0")))
    ap.add_argument("--mix", type=float, default=float(os.environ.get("CLAPTRAP_VC_MIX", "1.0")),
                    help="Mezcla con el TTS original (1.0 = todo Claptrap; 0.85 = menos robot, mejor pronunciacion).")
    ap.add_argument("--idle", type=int, default=int(os.environ.get("CLAPTRAP_VC_IDLE", "600")),
                    help="Segundos de inactividad antes de liberar la VRAM (0 = nunca).")
    ap.add_argument("--vram-limit", type=int, default=int(os.environ.get("CLAPTRAP_VC_VRAM_LIMIT", "2500")),
                    help="MiB de VRAM de OTROS procesos a partir de los cuales se libera (juego).")
    args = ap.parse_args()

    if not os.path.exists(args.checkpoint):
        print(f"[vc] ERROR: no existe el checkpoint {args.checkpoint}", file=sys.stderr)
        return 2
    if not os.path.exists(args.ref):
        print(f"[vc] ERROR: no existe la referencia {args.ref}", file=sys.stderr)
        return 2

    conv = Conversor(args.checkpoint, args.config, diffusion_steps=args.steps,
                     inference_cfg_rate=args.cfg_rate, semi_tone_shift=args.pitch,
                     mix=args.mix)
    ultimo = {"t": time.time()}
    parar = threading.Event()
    threading.Thread(target=vigilar, args=(conv, args.idle, args.vram_limit, ultimo, parar),
                     daemon=True).start()
    print(f"[vc] auto-descanso: {args.idle}s | limite VRAM ajena: {args.vram_limit} MiB", flush=True)
    # Precalentado al arrancar: si no, la primera frase real tarda ~16 s.
    if _gpu_ocupada(args.vram_limit):
        print("[vc] GPU ocupada por otro programa; no precargo al arrancar.", flush=True)
    else:
        print("[vc] precargando modelos al arrancar...", flush=True)
        try:
            conv.cargar()
            # Calentamiento real: cachea la referencia y los kernels de la
            # primera conversion (si no, la primera frase tarda ~16 s).
            import tempfile

            y, sr = librosa.load(args.ref, sr=None, mono=True)
            if sr and len(y) > sr:
                y = y[:sr]
            with tempfile.TemporaryDirectory() as td:
                origen = os.path.join(td, "warm.wav")
                salida = os.path.join(td, "warm_out.wav")
                sf.write(origen, y, sr)
                t0 = time.time()
                conv.convertir(origen, args.ref, salida,
                               steps=args.steps, cfg_rate=args.cfg_rate, mix=args.mix)
                print(f"[vc] calentamiento listo en {time.time() - t0:.1f}s", flush=True)
        except Exception as e:  # noqa: BLE001
            import traceback
            traceback.print_exc()
            print(f"[vc] no pude precargar al arrancar: {e}", flush=True)
        ultimo["t"] = time.time()
    servir(conv, args.ref, args.port, args.vram_limit, ultimo)
    return 0


if __name__ == "__main__":
    sys.exit(main())
