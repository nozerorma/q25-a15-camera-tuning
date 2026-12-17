#!/usr/bin/env python3
"""
Port Samsung Galaxy A15 (SM-A155F) ISP tuning tables into Zinwa Q25's
s5kjn1_mipi_raw_tuning.so via exact IdxMask scenario & ISO_GROUP mapping.
"""

import os
import re
import struct
import subprocess
import hashlib
from collections import defaultdict

Q25_ORIG = "/media/miguel/phd/backup/q25_fw_work/orig_device_s5kjn1_mipi_raw_tuning.so.bak"
Q25_IDXMGR = "/media/miguel/phd/backup/q25_fw_work/vendor/lib64/mt6789/s5kjn1_mipi_raw_IdxMgr.so"
Q25_MAPMGR = "/media/miguel/phd/backup/q25_fw_work/vendor/lib64/mt6789/libmtkcam_mapping_mgr.so"

A15_TUNING = "/media/miguel/phd/backup/q25_fw_work/ref_a15/s5kjn1_mipi_raw_tuning.so"
A15_IDXMGR = "/media/miguel/phd/backup/q25_fw_work/ref_a15/s5kjn1_mipi_raw_IdxMgr.so"
A15_MAPMGR = "/media/miguel/phd/backup/q25_fw_work/a15_fw/vendor/lib64/mt6789/libmtkcam_mapping_mgr.so"

OUT_DIR = "/media/miguel/phd/backup/q25_fw_work/a15_port"

# ISO bin remap: A15 IdxMgr uses ISO_GROUP[1] (18 bins)
# [20, 40, 80, 160, 240, 320, 480, 640, 800, 960, 1280, 1600, 1920, 2560, 3200, 4000, 5000, 6000]
# Q25 uses ISO_GROUP[0] (8 bins: [100,200,400,800,1600,3200,6400,9600]) -> [2,4,6,8,11,14,17,17]
# Q25 uses ISO_GROUP[1] (12 bins: +12800..25600) -> [2,4,6,8,11,14,17,17,17,17,17,17]
A15_G1_TO_Q25_G0 = [2, 4, 6, 8, 11, 14, 17, 17]
A15_G1_TO_Q25_G1 = [2, 4, 6, 8, 11, 14, 17, 17, 17, 17, 17, 17]

# Phase 2 luma-detail remap: shift Q25 ISO 200->A15[3](160) & ISO 400->A15[4](240)
# to eliminate the A15 ISO 240-480 YNR/EE softness cliff while keeping chroma NR strict.
A15_G1_TO_Q25_G0_CRISP = [2, 3, 4, 8, 11, 14, 17, 17]
A15_G1_TO_Q25_G1_CRISP = [2, 3, 4, 8, 11, 14, 17, 17, 17, 17, 17, 17]
CRISP_LUMA_MODS = {"YNR", "YNR_TBL", "YNR_LCE_LINK", "YNR_FD", "EE", "DM"}

# Per-element sizes for ISO-indexed modules; None means fixed-size (direct symbol index)
MOD_ELEM_SIZE = {
    "YNR": 208,
    "YNR_TBL": 1024,
    "YNR_LCE_LINK": 72,
    "YNR_FD": 160,
    "EE": 136,
    "DM": 96,
    "CNR_CNR": 116,
    "CNR_CCR": 48,
    "CNR_ABF": 40,
    "NR3D": 132,
    "LDNR": 124,
    "HFG": 116,
    "AD_NR": 44,
    "MSYUV": 832,
    "SW_MSF": 292,
    "MFNR": 512,
    "BSS": 416,
    "LCE": None,
    "DCE": None,
    "LTM": None,
    "GMA": None,
    "GMA_R3": None,
    "COLOR": None,
    "COLOR_PARAM": None,
    "CA_LTM": None,
    "CCM": None,
    "CCM_R3": None,
}

MOD_ID = {
    "LCE": 6,
    "GMA": 7,
    "DCE": 8,
    "DM": 9,
    "YNR": 10,
    "YNR_LCE_LINK": 11,
    "YNR_FD": 12,
    "CNR_CNR": 13,
    "EE": 14,
    "NR3D": 15,
    "HFG": 16,
    "LDNR": 21,
    "CNR_CCR": 22,
    "CNR_ABF": 23,
    "MFNR": 27,
    "BSS": 28,
    "CA_LTM": 29,
    "CCM": 30,
    "COLOR_PARAM": 31,
    "COLOR": 32,
    "YNR_TBL": 35,
    "LTM": 36,
    "SW_MSF": 41,
    "MSYUV": 42,
    "AD_NR": 45,
    "CCM_R3": 49,
    "GMA_R3": 50,
}

PACK_A_MODS = [
    "YNR", "YNR_TBL", "YNR_LCE_LINK", "YNR_FD",
    "EE", "DM", "CNR_CNR", "CNR_CCR", "CNR_ABF",
    "NR3D", "LDNR", "HFG", "AD_NR",
    "MSYUV", "SW_MSF", "MFNR", "BSS",
]
PACK_B_MODS = PACK_A_MODS + [
    "LCE", "DCE", "LTM", "GMA", "GMA_R3", "COLOR", "COLOR_PARAM", "CA_LTM",
]
PACK_C_MODS = PACK_B_MODS + ["CCM", "CCM_R3"]

PROFILE_PRIORITY = [
    "Capture",
    "Capture_DCE",
    "MFNR_Before_Blend",
    "MFNR_After_Blend",
    "MFNR_MSF_0",
    "Capture_MSF_0",
    "Preview",
    "Video",
    "Flash_Capture",
    "EIS_Preview",
    "EIS_Video",
    "E2EHDR_Preview",
    "E2EHDR_Video",
]


class ElfFile:
    def __init__(self, path):
        self.path = path
        with open(path, "rb") as f:
            self.data = bytearray(f.read())
        sec_out = subprocess.check_output(["readelf", "-SW", path], text=True)
        self.secs = []
        for line in sec_out.splitlines():
            m = re.match(
                r"\s*\[\s*\d+\]\s+(\S+)\s+\S+\s+([0-9a-f]+)\s+([0-9a-f]+)\s+([0-9a-f]+)",
                line,
            )
            if m:
                name, addr, off, sz = (
                    m.group(1),
                    int(m.group(2), 16),
                    int(m.group(3), 16),
                    int(m.group(4), 16),
                )
                if addr > 0 and sz > 0:
                    self.secs.append((addr, addr + sz, off, name))
        self.syms = {}
        nm_out = subprocess.check_output(["nm", "-D", "-S", path], text=True)
        for line in nm_out.splitlines():
            p = line.split()
            if len(p) == 4:
                self.syms[p[3]] = (int(p[0], 16), int(p[1], 16))

    def v2f(self, vaddr):
        for a0, a1, off, _ in self.secs:
            if a0 <= vaddr < a1:
                return off + (vaddr - a0)
        return None

    def read_cstr(self, vaddr):
        fo = self.v2f(vaddr)
        if fo is None:
            return None
        end = self.data.find(b"\x00", fo)
        return self.data[fo:end].decode("ascii", "replace")


def load_enums(mm_path, start_vaddr, count):
    elf = ElfFile(mm_path)
    fo = elf.v2f(start_vaddr)
    groups = [[]]
    for i in range(count):
        ptr = struct.unpack_from("<Q", elf.data, fo + i * 8)[0]
        s = elf.read_cstr(ptr)
        if s == "NUM":
            groups.append([])
        else:
            groups[-1].append(s)
    return groups


class IdxMgr:
    def __init__(self, path, arr_vaddr, enums):
        self.elf = ElfFile(path)
        self.enums = enums
        fo = self.elf.v2f(arr_vaddr)
        self.dims_max = struct.unpack_from("<16H", self.elf.data, fo)
        self.mod_ptrs = struct.unpack_from("<69Q", self.elf.data, fo + 32)
        self._cache = {}

    def get_entries(self, mod_id):
        if mod_id in self._cache:
            return self._cache[mod_id]
        fo_mod = self.elf.v2f(self.mod_ptrs[mod_id])
        mtype, _, dim_ns, _ = struct.unpack_from("<BBHI", self.elf.data, fo_mod)
        assert mtype == 0, f"Unexpected mtype={mtype} for mod_id={mod_id}"
        p_dims, p_exp, entry_and_ksz, p_entries = struct.unpack_from(
            "<4Q", self.elf.data, fo_mod + 8
        )
        entry_ns = entry_and_ksz & 0xFFFFFFFF
        key_sz = entry_and_ksz >> 32
        dims = struct.unpack_from(f"<{dim_ns}H", self.elf.data, self.elf.v2f(p_dims))
        offsets, acc = [], 0
        for d in dims:
            offsets.append(acc)
            acc += self.dims_max[d]
        fo_ent = self.elf.v2f(p_entries)
        entries = []
        for i in range(entry_ns):
            p_key, r0, r1, r2, r3 = struct.unpack_from("<QHHHH", self.elf.data, fo_ent + i * 16)
            mask = struct.unpack_from(f"<{key_sz}I", self.elf.data, self.elf.v2f(p_key))
            entries.append((mask, r0, r1, r2, r3))
        val = (dims, offsets, entries)
        self._cache[mod_id] = val
        return val

    def query(self, mod_id, dim_vals):
        dims, offsets, entries = self.get_entries(mod_id)
        for mask, r0, r1, r2, r3 in entries:
            ok = True
            for di, d in enumerate(dims):
                v = dim_vals.get(d, 0)
                if v >= self.dims_max[d]:
                    ok = False
                    break
                bit = offsets[di] + v
                if not ((mask[bit // 32] >> (bit % 32)) & 1):
                    ok = False
                    break
            if ok:
                return (r0, r1, r2, r3)
        return None

    def extract_slots(self, mod_id):
        """Return dict: (r0, r2_isogrp) -> list of decoded dim bit dicts."""
        dims, offsets, entries = self.get_entries(mod_id)
        slots = defaultdict(list)
        for mask, r0, r1, r2, r3 in entries:
            info = {}
            for di, d in enumerate(dims):
                bits = [
                    v
                    for v in range(self.dims_max[d])
                    if (mask[(offsets[di] + v) // 32] >> ((offsets[di] + v) % 32)) & 1
                ]
                info[d] = bits
            slots[(r0, r2)].append(info)
        return slots


class TuningTableStore:
    def __init__(self, elf, mod_name):
        self.elf = elf
        self.mod_name = mod_name
        self.elem_sz = MOD_ELEM_SIZE[mod_name]
        self.spans = []  # list of (start_idx, count, file_off, byte_size, sym_name)
        self.by_idx = {}
        pat = re.compile(rf"^s5kjn1mipiraw_{re.escape(mod_name)}_(\d+)$")
        for sym_name, (vaddr, sz) in elf.syms.items():
            m = pat.match(sym_name)
            if not m:
                continue
            idx = int(m.group(1))
            foff = elf.v2f(vaddr)
            assert foff is not None, f"Bad vaddr for {sym_name}"
            if self.elem_sz is None:
                self.spans.append((idx, 1, foff, sz, sym_name))
                self.by_idx[idx] = (foff, sz, sym_name)
            else:
                assert sz % self.elem_sz == 0, f"{sym_name}: sz={sz} not mult of {self.elem_sz}"
                cnt = sz // self.elem_sz
                self.spans.append((idx, cnt, foff, sz, sym_name))
                for k in range(cnt):
                    self.by_idx[idx + k] = (foff + k * self.elem_sz, self.elem_sz, sym_name)
        self.spans.sort()

    def read_elem(self, idx):
        foff, sz, _ = self.by_idx[idx]
        return bytes(self.elf.data[foff : foff + sz])

    def write_elem(self, idx, payload, allowed_ranges):
        foff, sz, _ = self.by_idx[idx]
        assert len(payload) == sz, f"Payload mismatch for {self.mod_name}[{idx}]: {len(payload)} != {sz}"
        allowed_ranges.append((foff, foff + sz))
        self.elf.data[foff : foff + sz] = payload


def pick_representative(entry_infos, q_enums):
    """Pick representative (profile_name, sm, flash, fd) from Q25 slot entries."""
    # Collect (prof_name, sm_set) pairs per entry so Preview/Video on sm=0..2
    # aren't misclassified as Capture when Capture only matches an unused custom sm.
    prof_sms = defaultdict(set)
    all_profs = []
    all_sms = set()
    all_flashes = set()
    all_fds = set()
    for info in entry_infos:
        sms = set(info.get(1, []))
        if len(sms) < 10:
            all_sms.update(sms)
        for p in info.get(0, []):
            if p < len(q_enums[1]):
                pname = q_enums[1][p]
                all_profs.append(pname)
                prof_sms[pname].update(sms)
        if 4 in info and len(info[4]) < 4:
            all_flashes.update(info[4])
        if 6 in info and len(info[6]) < 2:
            all_fds.update(info[6])

    chosen_prof = all_profs[0] if all_profs else "Capture"
    # First pass: prefer Capture/MFNR only if they match sm=0 or sm=1
    for cand in PROFILE_PRIORITY:
        if cand in prof_sms:
            if cand in ("Capture", "Capture_DCE", "zHDR_Capture") and not (prof_sms[cand] & {0, 1}):
                continue
            chosen_prof = cand
            break

    cand_sms = prof_sms.get(chosen_prof, all_sms)
    valid_sms = [s for s in sorted(cand_sms) if s < 10]
    sm = valid_sms[0] if valid_sms else (sorted(all_sms)[0] if all_sms else 0)
    flash = sorted(all_flashes)[0] if all_flashes else 0
    fd = sorted(all_fds)[0] if all_fds else 0
    return chosen_prof, sm, flash, fd


def map_q25_to_a15_slot(mod_name, q_entry_infos, q_enums, a_idx, a_enums):
    prof_name, q_sm, q_flash, q_fd = pick_representative(q_entry_infos, q_enums)
    mod_id = MOD_ID[mod_name]

    # Map Q25 SensorMode to A15 SensorMode
    if "Video" in prof_name:
        a_sm = 2 if q_sm == 2 else 0
    else:
        a_sm = 0

    candidates = []
    if prof_name in a_enums[1]:
        a_pid = a_enums[1].index(prof_name)
        candidates.append({0: a_pid, 1: a_sm, 4: q_flash, 5: 0, 6: q_fd})
        candidates.append({0: a_pid, 1: a_sm, 4: 0, 5: 0, 6: q_fd})
        candidates.append({0: a_pid, 1: 0, 4: 0, 5: 0, 6: 0})

    # Semantic fallbacks for Q25-only profiles (AIISP, DSDN, VHDR, E2EHDR, Capture_MSF)
    if "MSF" in prof_name and "MFNR" in prof_name:
        p = a_enums[1].index("MFNR_MSF_0")
        candidates.append({0: p, 1: 0, 4: q_flash, 5: 0, 6: q_fd})
        candidates.append({0: p, 1: 0, 4: 0, 5: 0, 6: 0})
    elif "MSF" in prof_name and "Capture" in prof_name:
        for alt in ("Capture_MSF_0", "MFNR_MSF_0", "Capture"):
            if alt in a_enums[1]:
                p = a_enums[1].index(alt)
                candidates.append({0: p, 1: 0, 4: 0, 5: 0, 6: q_fd})
    elif any(k in prof_name for k in ("Capture", "MFNR", "AIISP")):
        p = a_enums[1].index("Capture")
        candidates.append({0: p, 1: 0, 4: q_flash, 5: 0, 6: q_fd})
        candidates.append({0: p, 1: 0, 4: 0, 5: 0, 6: 0})
    elif "Video" in prof_name:
        p = a_enums[1].index("Video")
        candidates.append({0: p, 1: 2, 4: 0, 5: 0, 6: q_fd})
        candidates.append({0: p, 1: 0, 4: 0, 5: 0, 6: 0})
    else:
        p = a_enums[1].index("Preview")
        candidates.append({0: p, 1: 0, 4: 0, 5: 0, 6: q_fd})
        candidates.append({0: p, 1: 0, 4: 0, 5: 0, 6: 0})

    for dims in candidates:
        res = a_idx.query(mod_id, dims)
        if res is not None:
            return res[0], res[2], f"{prof_name}(sm={q_sm},fl={q_flash},fd={q_fd}) -> {a_enums[1][dims[0]]}(sm={dims[1]},fd={dims[6]})"

    # Last resort for modules that only exist under MFNR/Capture_MSF (e.g. MFNR, BSS, SW_MSF, MSYUV)
    _, _, entries = a_idx.get_entries(mod_id)
    if entries:
        return entries[0][1], entries[0][3], f"{prof_name} -> A15_first_entry"
    return None


def build_canonical_slot_map(mod_name, q_idx, q_enums, a_idx, a_enums):
    """Query Q25 IdxMgr with canonical (Profile, SensorMode, Flash, FD) combos in priority order."""
    mod_id = MOD_ID[mod_name]
    canonical = {}
    # Order matters: exact primary Capture/MFNR/Preview/Video/HDR scenarios first
    scenarios = [
        ("Capture", 1, 0, 0, "Capture", 0, 0, 0),
        ("Capture", 1, 0, 1, "Capture", 0, 0, 1),
        ("Capture", 1, 1, 0, "Capture", 0, 1, 0),
        ("Capture", 0, 0, 0, "Capture", 0, 0, 0),
        ("Capture", 0, 0, 1, "Capture", 0, 0, 1),
        ("Capture", 0, 1, 0, "Capture", 0, 1, 0),
        ("MFNR_Before_Blend", 1, 0, 0, "MFNR_Before_Blend", 0, 0, 0),
        ("MFNR_Before_Blend", 1, 0, 1, "MFNR_Before_Blend", 0, 0, 1),
        ("MFNR_Before_Blend", 0, 0, 0, "MFNR_Before_Blend", 0, 0, 0),
        ("MFNR_Before_Blend", 0, 0, 1, "MFNR_Before_Blend", 0, 0, 1),
        ("MFNR_After_Blend", 1, 0, 0, "MFNR_After_Blend", 0, 0, 0),
        ("MFNR_After_Blend", 1, 0, 1, "MFNR_After_Blend", 0, 0, 1),
        ("MFNR_After_Blend", 0, 0, 0, "MFNR_After_Blend", 0, 0, 0),
        ("MFNR_After_Blend", 0, 0, 1, "MFNR_After_Blend", 0, 0, 1),
        ("MFNR_MSF_0", 0, 0, 0, "MFNR_MSF_0", 0, 0, 0),
        ("MFNR_MSF_0", 0, 0, 1, "MFNR_MSF_0", 0, 0, 1),
        ("Capture_MSF_0", 0, 0, 0, "MFNR_MSF_0", 0, 0, 0),
        ("Capture_MSF_0", 0, 0, 1, "MFNR_MSF_0", 0, 0, 1),
        ("Preview", 0, 0, 0, "Preview", 0, 0, 0),
        ("Preview", 0, 0, 1, "Preview", 0, 0, 1),
        ("Preview", 2, 0, 0, "Preview", 0, 0, 0),
        ("Video", 2, 0, 0, "Video", 2, 0, 0),
        ("Video", 0, 0, 0, "Video", 2, 0, 0),
        ("Flash_Capture", 1, 1, 0, "Capture", 0, 1, 0),
        ("zHDR_Capture", 0, 0, 0, "zHDR_Capture", 0, 0, 0),
        ("E2EHDR_Preview", 0, 0, 0, "E2EHDR_Preview", 0, 0, 0),
        ("E2EHDR_Video", 0, 0, 0, "E2EHDR_Video", 0, 0, 0),
        ("mHDR_Preview", 0, 0, 0, "mHDR_Preview", 0, 0, 0),
        ("mHDR_Video", 5, 0, 0, "mHDR_Video", 2, 0, 0),
    ]
    for qp, qsm, qfl, qfd, ap, asm, afl, afd in scenarios:
        if qp not in q_enums[1] or ap not in a_enums[1]:
            continue
        qres = q_idx.query(mod_id, {0: q_enums[1].index(qp), 1: qsm, 4: qfl, 5: 0, 6: qfd})
        if qres is None:
            continue
        key = (qres[0], qres[2])
        if key in canonical:
            continue
        ares = a_idx.query(mod_id, {0: a_enums[1].index(ap), 1: asm, 4: afl, 5: 0, 6: afd})
        if ares is None:
            ares = a_idx.query(mod_id, {0: a_enums[1].index(ap), 1: 0, 4: 0, 5: 0, 6: afd})
        if ares is None and ap != "Capture" and "Capture" in a_enums[1]:
            ares = a_idx.query(mod_id, {0: a_enums[1].index("Capture"), 1: 0, 4: 0, 5: 0, 6: afd})
        if ares is not None:
            canonical[key] = (ares[0], ares[2], f"[canon] {qp}(sm={qsm},fl={qfl},fd={qfd}) -> {ap}(sm={asm},fd={afd})")
    return canonical


def _s13(x):
    x &= 0x1FFF
    return x - 0x2000 if x >= 0x1000 else x


def _gma_scurve(v):
    u = v / 1023.0
    t = u ** 1.20
    y = t / (t + 0.82 * (1.0 - t))
    return max(0, min(1023, int(round(y * 1023.0))))


def transform_gma_dehaze(payload):
    """Apply smooth anti-veil black-toe + contrast S-curve to all 4x192 GMA curves."""
    assert len(payload) == 3384, f"Unexpected GMA size: {len(payload)}"
    words = list(struct.unpack("<846I", payload))
    for c in range(4):
        base = c * 192
        prev = [-1, -1, -1]
        for i in range(192):
            w = words[base + i]
            top2 = w >> 30
            assert top2 == 0, f"Unexpected GMA top2!=0 at c={c} i={i}: 0x{w:08x}"
            ch = [w & 0x3FF, (w >> 10) & 0x3FF, (w >> 20) & 0x3FF]
            ch_new = [_gma_scurve(v) for v in ch]
            for j in range(3):
                if i == 0:
                    assert ch_new[j] == 0, f"Expected v[0]==0, got {ch_new[j]}"
                assert ch_new[j] >= prev[j], (
                    f"Non-monotonic GMA curve c={c} ch={j} i={i}: {prev[j]} -> {ch_new[j]}"
                )
                prev[j] = ch_new[j]
            words[base + i] = ch_new[0] | (ch_new[1] << 10) | (ch_new[2] << 20)
    return struct.pack("<846I", *words)


def transform_ccm_vivid(payload, sat_gain=1.18):
    """Apply white-preserving Rec.709 saturation boost to all 10 3x3 matrices in CCM."""
    assert len(payload) == 2256, f"Unexpected CCM size: {len(payload)}"
    words = list(struct.unpack("<564I", payload))
    luma = (0.2126, 0.7152, 0.0722)
    sat = [
        [
            (1.0 - sat_gain) * luma[j] + (sat_gain if i == j else 0.0)
            for j in range(3)
        ]
        for i in range(3)
    ]
    mat_count = 0
    for k in range(4, 559, 6):
        c00, c01 = _s13(words[k]), _s13(words[k] >> 16)
        c02 = _s13(words[k + 1])
        c10, c11 = _s13(words[k + 2]), _s13(words[k + 2] >> 16)
        c12 = _s13(words[k + 3])
        c20, c21 = _s13(words[k + 4]), _s13(words[k + 4] >> 16)
        c22 = _s13(words[k + 5])
        if (
            510 <= (c00 + c01 + c02) <= 514
            and 510 <= (c10 + c11 + c12) <= 514
            and 510 <= (c20 + c21 + c22) <= 514
            and c00 > 0
            and c11 > 0
            and c22 > 0
        ):
            mat_count += 1
            m = [[c00, c01, c02], [c10, c11, c12], [c20, c21, c22]]
            m_new = []
            for r in range(3):
                row = [
                    int(round(sum(sat[r][p] * m[p][c] for p in range(3))))
                    for c in range(3)
                ]
                row[r] += 512 - sum(row)
                assert sum(row) == 512, f"Row sum != 512: {row}"
                for v in row:
                    assert -4096 <= v <= 4095, f"s13 overflow: {v}"
                m_new.append(row)

            words[k] = (words[k] & ~0x1FFF1FFF) | (m_new[0][0] & 0x1FFF) | ((m_new[0][1] & 0x1FFF) << 16)
            words[k + 1] = (words[k + 1] & ~0x1FFF) | (m_new[0][2] & 0x1FFF)
            words[k + 2] = (words[k + 2] & ~0x1FFF1FFF) | (m_new[1][0] & 0x1FFF) | ((m_new[1][1] & 0x1FFF) << 16)
            words[k + 3] = (words[k + 3] & ~0x1FFF) | (m_new[1][2] & 0x1FFF)
            words[k + 4] = (words[k + 4] & ~0x1FFF1FFF) | (m_new[2][0] & 0x1FFF) | ((m_new[2][1] & 0x1FFF) << 16)
            words[k + 5] = (words[k + 5] & ~0x1FFF) | (m_new[2][2] & 0x1FFF)
    assert mat_count == 10, f"Expected 10 CCM matrices, got {mat_count}"
    return struct.pack("<564I", *words)


def transform_ee_crisp(payload, qb):
    """Apply asymmetric anti-halo edge crispness + dim-light coring refinement to EE."""
    assert len(payload) == 136, f"Unexpected EE size: {len(payload)}"
    words = list(struct.unpack("<34I", payload))
    w2, w14, w15 = words[2], words[14], words[15]
    h1_c = w2 & 0xFF
    h2_c = (w2 >> 8) & 0xFF
    h3_c = (w2 >> 16) & 0xFF
    core = (w2 >> 24) & 0xFF
    clip = w14 & 0xFF
    neg = w15 & 0xFF
    pos = (w15 >> 8) & 0xFF

    if neg == 0 and pos == 0:
        return payload

    if qb in (0, 1, 2):
        neg = min(32, int(round(neg * 1.25)))
        pos = min(28, int(round(pos * 1.15)))
    elif qb == 3:
        neg = min(32, int(round(neg * 1.25)))
        pos = min(28, int(round(pos * 1.13)))
        if core > 6:
            core = 6
        h1_c = min(h1_c, 4)
        h2_c = min(h2_c, 4)
        h3_c = min(h3_c, 4)
    elif qb == 4:
        neg = min(32, int(round(neg * 1.16)))
        pos = min(28, int(round(pos * 1.08)))
    else:
        neg = min(32, int(round(neg * 1.10)))
        pos = min(28, int(round(pos * 1.05)))

    if qb in (2, 3, 4) and 30 <= clip < 56:
        clip = 56

    words[2] = h1_c | (h2_c << 8) | (h3_c << 16) | (core << 24)
    words[14] = (w14 & ~0xFF) | clip
    words[15] = (w15 & ~0xFFFF) | neg | (pos << 8)
    return struct.pack("<34I", *words)


def build_pack(
    pack_name,
    mod_list,
    q_idx,
    q_enums,
    a_idx,
    a_enums,
    a_elf,
    post_transforms=None,
    iso_bin_overrides=None,
):
    post_transforms = post_transforms or {}
    iso_bin_overrides = iso_bin_overrides or {}
    q_elf = ElfFile(Q25_ORIG)
    orig_bytes = bytes(q_elf.data)
    allowed_ranges = []
    report_lines = [f"=== {pack_name} ==="]

    for mod_name in mod_list:
        mod_id = MOD_ID[mod_name]
        elem_sz = MOD_ELEM_SIZE[mod_name]
        q_store = TuningTableStore(q_elf, mod_name)
        a_store = TuningTableStore(a_elf, mod_name)
        q_slots = q_idx.extract_slots(mod_id)
        canon_map = build_canonical_slot_map(mod_name, q_idx, q_enums, a_idx, a_enums)
        tx = post_transforms.get(mod_name)

        patched_bins = 0
        patched_syms = set()
        slot_logs = []

        # Also track which Q25 indices are covered by IdxMgr slots
        covered_q_indices = set()
        for (q_r0, q_isogrp), entry_infos in sorted(q_slots.items()):
            mapped = canon_map.get((q_r0, q_isogrp))
            if mapped is None:
                mapped = map_q25_to_a15_slot(mod_name, entry_infos, q_enums, a_idx, a_enums)
            if mapped is None:
                slot_logs.append(f"  SKIP {mod_name} q_r0={q_r0}: no A15 match")
                continue
            a_r0, a_isogrp, desc = mapped
            assert a_isogrp == 1, f"Expected A15 isoGrp=1 for {mod_name} a_r0={a_r0}, got {a_isogrp}"

            if elem_sz is None:
                if q_r0 in q_store.by_idx and a_r0 in a_store.by_idx:
                    payload = a_store.read_elem(a_r0)
                    if tx is not None:
                        payload = tx(payload)
                    q_store.write_elem(q_r0, payload, allowed_ranges)
                    covered_q_indices.add(q_r0)
                    patched_bins += 1
                    patched_syms.add(q_store.by_idx[q_r0][2])
                    slot_logs.append(f"  q_r0={q_r0:4d} <- a_r0={a_r0:4d} | {desc}")
            else:
                if mod_name in iso_bin_overrides:
                    g0_map, g1_map = iso_bin_overrides[mod_name]
                else:
                    g0_map, g1_map = A15_G1_TO_Q25_G0, A15_G1_TO_Q25_G1

                if q_isogrp == 0:
                    bin_map = g0_map
                elif q_isogrp == 1:
                    bin_map = g1_map
                else:
                    raise ValueError(f"Unsupported q_isogrp={q_isogrp} for {mod_name}")

                for qb, ab in enumerate(bin_map):
                    qi = q_r0 + qb
                    ai = a_r0 + ab
                    if qi in q_store.by_idx and ai in a_store.by_idx:
                        payload = a_store.read_elem(ai)
                        if tx is not None:
                            payload = tx(payload, qb)
                        q_store.write_elem(qi, payload, allowed_ranges)
                        covered_q_indices.add(qi)
                        patched_bins += 1
                        patched_syms.add(q_store.by_idx[qi][2])
                slot_logs.append(f"  q_r0={q_r0:4d}(grp{q_isogrp},{len(bin_map)}b) <- a_r0={a_r0:4d}(grp1) | {desc}")

        # Report any unreferenced Q25 indices (e.g. legacy unused symbols)
        unreferenced = sorted(set(q_store.by_idx.keys()) - covered_q_indices)
        report_lines.append(
            f"[{mod_name}] patched_slots={len(q_slots)} patched_elems={patched_bins} "
            f"patched_syms={len(patched_syms)}/{len(q_store.spans)} unreferenced_elems={len(unreferenced)}"
        )
        report_lines.extend(slot_logs)

    out_path = os.path.join(OUT_DIR, f"{pack_name}.so")
    with open(out_path, "wb") as f:
        f.write(q_elf.data)

    # Integrity verification: size exact & every changed byte inside allowed_ranges
    assert len(q_elf.data) == len(orig_bytes), f"Size changed: {len(q_elf.data)} != {len(orig_bytes)}"
    allowed_ranges.sort()
    merged = []
    for s, e in allowed_ranges:
        if merged and s <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], e))
        else:
            merged.append((s, e))

    # Fast byte diff check via memoryview / range mask
    changed_bytes = 0
    outside = 0
    in_idx = 0
    # Build bytearray mask of allowed offsets
    mask = bytearray(len(orig_bytes))
    for s, e in merged:
        mask[s:e] = b"\x01" * (e - s)
    for i, (a, b) in enumerate(zip(orig_bytes, q_elf.data)):
        if a != b:
            changed_bytes += 1
            if not mask[i]:
                outside += 1
    assert outside == 0, f"CRITICAL: {outside} bytes modified outside target symbol spans!"
    sha = hashlib.sha256(q_elf.data).hexdigest()
    report_lines.append(
        f"VERIFIED {out_path}: size={len(q_elf.data)} changed_bytes={changed_bytes} outside_target={outside} sha256={sha}\n"
    )
    return out_path, sha, changed_bytes, "\n".join(report_lines)


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    q_enums = load_enums(Q25_MAPMGR, 0x13008, 321)
    a_enums = load_enums(A15_MAPMGR, 0x34008, 390)
    q_idx = IdxMgr(Q25_IDXMGR, 0x4008, q_enums)
    a_idx = IdxMgr(A15_IDXMGR, 0x8008, a_enums)
    a_elf = ElfFile(A15_TUNING)

    reports = []
    pack_d_tx = {
        "GMA": transform_gma_dehaze,
        "GMA_R3": transform_gma_dehaze,
        "CCM": transform_ccm_vivid,
        "CCM_R3": transform_ccm_vivid,
    }
    pack_e_tx = {
        "GMA": transform_gma_dehaze,
        "GMA_R3": transform_gma_dehaze,
        "CCM": lambda p: transform_ccm_vivid(p, sat_gain=1.24),
        "CCM_R3": lambda p: transform_ccm_vivid(p, sat_gain=1.24),
        "EE": transform_ee_crisp,
    }
    pack_e_iso = {
        m: (A15_G1_TO_Q25_G0_CRISP, A15_G1_TO_Q25_G1_CRISP) for m in CRISP_LUMA_MODS
    }
    for pack_name, mods, tx, iso_ov in [
        ("pack_A_sharp_nr", PACK_A_MODS, None, None),
        ("pack_B_full_tone", PACK_B_MODS, None, None),
        ("pack_C_with_ccm", PACK_C_MODS, None, None),
        ("pack_D_a15_dehaze_vivid", PACK_C_MODS, pack_d_tx, None),
        ("pack_E_a15_crisp_vivid", PACK_C_MODS, pack_e_tx, pack_e_iso),
    ]:
        out_path, sha, changed, rep = build_pack(
            pack_name,
            mods,
            q_idx,
            q_enums,
            a_idx,
            a_enums,
            a_elf,
            post_transforms=tx,
            iso_bin_overrides=iso_ov,
        )
        print(f"{pack_name}: changed={changed} B, sha256={sha}")
        reports.append(rep)

    # Log exact GMA, CCM, EE, and YNR before/after for Pack C/D/E
    c_elf = ElfFile(os.path.join(OUT_DIR, "pack_C_with_ccm.so"))
    d_elf = ElfFile(os.path.join(OUT_DIR, "pack_D_a15_dehaze_vivid.so"))
    e_elf = ElfFile(os.path.join(OUT_DIR, "pack_E_a15_crisp_vivid.so"))
    c_gma = struct.unpack("<846I", TuningTableStore(c_elf, "GMA").read_elem(0))
    d_gma = struct.unpack("<846I", TuningTableStore(d_elf, "GMA").read_elem(0))
    pts = [0, 2, 6, 16, 32, 64, 96, 128, 160, 191]
    print("GMA_0000 c0 PackC:", [c_gma[i] & 0x3FF for i in pts])
    print("GMA_0000 c0 PackD:", [d_gma[i] & 0x3FF for i in pts])
    c_ccm = struct.unpack("<564I", TuningTableStore(c_elf, "CCM").read_elem(0))
    d_ccm = struct.unpack("<564I", TuningTableStore(d_elf, "CCM").read_elem(0))
    e_ccm = struct.unpack("<564I", TuningTableStore(e_elf, "CCM").read_elem(0))
    for k in [4, 16]:
        cm = [_s13(c_ccm[k]), _s13(c_ccm[k]>>16), _s13(c_ccm[k+1]),
              _s13(c_ccm[k+2]), _s13(c_ccm[k+2]>>16), _s13(c_ccm[k+3]),
              _s13(c_ccm[k+4]), _s13(c_ccm[k+4]>>16), _s13(c_ccm[k+5])]
        dm = [_s13(d_ccm[k]), _s13(d_ccm[k]>>16), _s13(d_ccm[k+1]),
              _s13(d_ccm[k+2]), _s13(d_ccm[k+2]>>16), _s13(d_ccm[k+3]),
              _s13(d_ccm[k+4]), _s13(d_ccm[k+4]>>16), _s13(d_ccm[k+5])]
        em = [_s13(e_ccm[k]), _s13(e_ccm[k]>>16), _s13(e_ccm[k+1]),
              _s13(e_ccm[k+2]), _s13(e_ccm[k+2]>>16), _s13(e_ccm[k+3]),
              _s13(e_ccm[k+4]), _s13(e_ccm[k+4]>>16), _s13(e_ccm[k+5])]
        print(f"CCM_0000 w[{k:2d}] PackC:", [round(x/512, 3) for x in cm])
        print(f"CCM_0000 w[{k:2d}] PackD:", [round(x/512, 3) for x in dm])
        print(f"CCM_0000 w[{k:2d}] PackE:", [round(x/512, 3) for x in em])

    d_ee_st, e_ee_st = TuningTableStore(d_elf, "EE"), TuningTableStore(e_elf, "EE")
    d_ynr_st, e_ynr_st = TuningTableStore(d_elf, "YNR"), TuningTableStore(e_elf, "YNR")
    q_isos = [100, 200, 400, 800, 1600, 3200]
    print("\n=== EE_0000 / YNR_0000 comparison (Pack D vs Pack E, ISO 100..3200) ===")
    for qb, iso in enumerate(q_isos):
        de = struct.unpack("<34I", d_ee_st.read_elem(qb))
        ee = struct.unpack("<34I", e_ee_st.read_elem(qb))
        dy = struct.unpack("<52I", d_ynr_st.read_elem(qb))
        ey = struct.unpack("<52I", e_ynr_st.read_elem(qb))
        d_core = (de[2]>>24)&0xFF, (de[2]&0xFF, (de[2]>>8)&0xFF, (de[2]>>16)&0xFF)
        e_core = (ee[2]>>24)&0xFF, (ee[2]&0xFF, (ee[2]>>8)&0xFF, (ee[2]>>16)&0xFF)
        d_clip, e_clip = de[14]&0xFF, ee[14]&0xFF
        d_np, e_np = (de[15]&0xFF, (de[15]>>8)&0xFF), (ee[15]&0xFF, (ee[15]>>8)&0xFF)
        print(f"  ISO{iso:4d}: D[core={d_core} clip={d_clip:2d} neg/pos={d_np} YNR_w14=0x{dy[14]:08x}] -> E[core={e_core} clip={e_clip:2d} neg/pos={e_np} YNR_w14=0x{ey[14]:08x}]")

    rep_path = os.path.join(OUT_DIR, "mapping_report.txt")
    with open(rep_path, "w") as f:
        f.write("\n".join(reports))
    print(f"Saved mapping report to {rep_path}")


if __name__ == "__main__":
    main()
