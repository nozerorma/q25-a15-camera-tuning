#!/usr/bin/env python3
"""
Generate compact gzip-9 binary delta patches (Q25P format) from Q25 stock
s5kjn1_mipi_raw_tuning.so to Pack C (A15 Pure) and Pack E (A15 Crisp & Vivid v1.1),
and verify bit-for-bit round-trip reconstruction.
"""

import gzip
import hashlib
import os
import struct

STOCK_PATH = "/media/miguel/phd/backup/q25_fw_work/orig_device_s5kjn1_mipi_raw_tuning.so.bak"
PACK_C_PATH = "/media/miguel/phd/backup/q25_fw_work/a15_port/pack_C_with_ccm.so"
PACK_E_PATH = "/media/miguel/phd/backup/q25_fw_work/a15_port/pack_E_a15_crisp_vivid.so"
OUT_DIR = "/media/miguel/phd/backup/q25_fw_work/a15_port"


def build_q25p_patch(stock: bytes, target: bytes, gap_merge: int = 16) -> bytes:
    assert len(stock) == len(target), f"Size mismatch: {len(stock)} != {len(target)}"
    n = len(stock)
    spans = []
    i = 0
    while i < n:
        if stock[i] != target[i]:
            s = i
            while i < n:
                if stock[i] != target[i]:
                    i += 1
                else:
                    j = i
                    while j < n and (j - i) < gap_merge and stock[j] == target[j]:
                        j += 1
                    if j < n and (j - i) < gap_merge and stock[j] != target[j]:
                        i = j
                    else:
                        break
            spans.append((s, i))
        else:
            i += 1

    stock_sha = hashlib.sha256(stock).digest()
    target_sha = hashlib.sha256(target).digest()
    buf = bytearray()
    buf += b"Q25P"
    buf += stock_sha
    buf += target_sha
    buf += struct.pack("<II", n, len(spans))
    for s, e in spans:
        buf += struct.pack("<II", s, e - s)
        buf += target[s:e]
    return gzip.compress(bytes(buf), compresslevel=9)


def apply_q25p_patch(stock: bytes, gz_patch: bytes) -> bytes:
    raw = gzip.decompress(gz_patch)
    assert raw[:4] == b"Q25P", f"Bad magic: {raw[:4]}"
    stock_sha = raw[4:36]
    target_sha = raw[36:68]
    file_size, span_count = struct.unpack_from("<II", raw, 68)
    assert len(stock) == file_size, f"Size mismatch: {len(stock)} != {file_size}"
    assert hashlib.sha256(stock).digest() == stock_sha, "Stock SHA-256 mismatch"
    out = bytearray(stock)
    pos = 76
    for _ in range(span_count):
        off, length = struct.unpack_from("<II", raw, pos)
        pos += 8
        assert 0 <= off and off + length <= file_size, f"Out of bounds span {off}+{length}"
        out[off : off + length] = raw[pos : pos + length]
        pos += length
    assert pos == len(raw), f"Trailing patch bytes: {pos} != {len(raw)}"
    res = bytes(out)
    assert hashlib.sha256(res).digest() == target_sha, "Target SHA-256 mismatch"
    return res


def main():
    stock = open(STOCK_PATH, "rb").read()
    for out_name, target_path in [
        ("a15_pure.patch.gz", PACK_C_PATH),
        ("a15_vivid.patch.gz", PACK_E_PATH),
    ]:
        target = open(target_path, "rb").read()
        gz = build_q25p_patch(stock, target)
        reconstructed = apply_q25p_patch(stock, gz)
        assert reconstructed == target, f"Bit-for-bit verification failed for {out_name}"
        out_path = os.path.join(OUT_DIR, out_name)
        with open(out_path, "wb") as f:
            f.write(gz)
        print(
            f"Verified {out_name}: {len(gz)} bytes, "
            f"target_sha256={hashlib.sha256(target).hexdigest()}"
        )


if __name__ == "__main__":
    main()
