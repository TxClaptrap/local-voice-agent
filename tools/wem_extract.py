#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""wem_extract.py -- Extrae los .wem (RIFF/WAVE) de un .pck de Wwise escaneando
el fichero y parseando los chunks RIFF. Guarda el nombre si hay un chunk
LIST/labl (nombre del evento/dialogo)."""
import os
import struct
import sys


def extraer(pck: str, outdir: str) -> int:
    data = open(pck, "rb").read()
    n = len(data)
    os.makedirs(outdir, exist_ok=True)
    base = os.path.splitext(os.path.basename(pck))[0]
    pos = 0
    i = 0
    while True:
        idx = data.find(b"RIFF", pos)
        if idx < 0:
            break
        if idx + 12 > n or data[idx + 8:idx + 12] != b"WAVE":
            pos = idx + 4
            continue
        # Recorremos los chunks del RIFF para localizar 'data' y, si hay, el nombre.
        p = idx + 12
        nombre = None
        data_off = data_len = None
        while p + 8 <= n:
            cid = data[p:p + 4]
            csz = struct.unpack_from("<I", data, p + 4)[0]
            if cid == b"data":
                data_off, data_len = p + 8, csz
                break
            if cid == b"LIST":
                sub = data[p + 8:p + 8 + csz]
                k = sub.find(b"labl")
                if k >= 0 and k + 8 <= len(sub):
                    lsz = struct.unpack_from("<I", sub, k + 4)[0]
                    crudo = sub[k + 8:k + 8 + lsz]
                    nombre = crudo.rstrip(b"\x00").decode("latin-1", "replace").strip()
            p += 8 + csz + (csz & 1)
        if data_off is None or data_len == 0:
            pos = idx + 4
            continue
        total = data_off + data_len - idx
        if total <= 0 or idx + total > n:
            pos = idx + 4
            continue
        blob = bytearray(data[idx:idx + total])
        struct.pack_into("<I", blob, 4, total - 8)  # corregimos el tamano RIFF
        i += 1
        seguro = "".join(c for c in (nombre or "") if c.isalnum() or c in "_-")[:90]
        fn = f"{base}_{i:05d}" + (f"~{seguro}" if seguro else "") + ".wem"
        with open(os.path.join(outdir, fn), "wb") as f:
            f.write(blob)
        pos = idx + total
    print(f"extraidos {i} .wem desde {pck}")
    return i


if __name__ == "__main__":
    extraer(sys.argv[1], sys.argv[2])
