#!/usr/bin/env python3
"""Quantitative + visual 3-way A/B comparison for Q25 camera tuning."""

import glob
import os
import re
import numpy as np
from PIL import Image, ImageDraw, ImageFont

import sys

AB_DIR = sys.argv[1] if len(sys.argv) > 1 else "/media/miguel/phd/backup/q25_fw_work/a15_port/ab2_comparison"
PREFIX = sys.argv[2] if len(sys.argv) > 2 else "ab2"
SCRATCH_DIR = "/home/miguel/.gemini/antigravity/brain/cbe0d465-93c4-480f-9b3a-cfcec9d0a2a4/scratch"

VARIANTS = [
    (f"{PREFIX}_stock", "STOCK Q25"),
    (f"{PREFIX}_pack_C", "PACK C (A15 PURE)"),
    (f"{PREFIX}_pack_D", "PACK D (A15 + DEHAZE/VIVID)"),
]


def read_raw_dng(dng_path):
    with open(dng_path, "rb") as f:
        b = f.read()
    px_bytes = 4080 * 3060 * 2
    return np.frombuffer(b[-px_bytes:], dtype="<u2").reshape(3060, 4080)


def parse_meta(txt_path):
    txt = open(txt_path).read()
    iso = re.search(r"android\.sensor\.sensitivity\s*=\s*(\d+)", txt)
    exp = re.search(r"android\.sensor\.exposureTime\s*=\s*(\d+)", txt)
    ccm = re.search(r"transform = ColorSpaceTransform\((.*?)\)\n", txt)
    gains = re.search(r"gains = RggbChannelVector\{(.*?)\}", txt)
    return {
        "iso": int(iso.group(1)) if iso else -1,
        "exp_ms": int(exp.group(1)) / 1e6 if exp else -1.0,
        "ccm": ccm.group(1) if ccm else "?",
        "gains": gains.group(1) if gains else "?",
    }


def metrics_for_pair(jpg_path):
    im = Image.open(jpg_path).convert("RGB")
    arr = np.asarray(im, dtype=np.float32)
    luma = 0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2]

    # RAW stats
    dng_path = jpg_path[:-4] + ".dng"
    raw = read_raw_dng(dng_path) if os.path.exists(dng_path) else None
    raw_mean = float(raw.mean()) if raw is not None else -1.0
    raw_p50 = float(np.percentile(raw, 50)) if raw is not None else -1.0

    # Central texture metrics
    h, w = luma.shape
    cy, cx = h // 2, w // 2
    crop = luma[cy - 700 : cy + 700, cx - 700 : cx + 700]
    lap = (
        -4 * crop[1:-1, 1:-1]
        + crop[:-2, 1:-1]
        + crop[2:, 1:-1]
        + crop[1:-1, :-2]
        + crop[1:-1, 2:]
    )
    gx = crop[:, 1:] - crop[:, :-1]
    gy = crop[1:, :] - crop[:-1, :]
    sobel = float(np.mean(np.sqrt(gx[:-1, :] ** 2 + gy[:, :-1] ** 2)))
    lap_var = float(np.var(lap))

    # Flatness / noise proxy: split central region into 32x32 tiles and take 10th percentile std
    t = 32
    th, tw = crop.shape[0] // t, crop.shape[1] // t
    tiles = crop[: th * t, : tw * t].reshape(th, t, tw, t).std(axis=(1, 3))
    flat_noise = float(np.percentile(tiles, 10))

    # Local contrast (64x64 blocks across full frame)
    bs = 64
    bh, bw = h // bs, w // bs
    blk = luma[: bh * bs, : bw * bs].reshape(bh, bs, bw, bs).std(axis=(1, 3))

    # HSV saturation
    mx = arr.max(axis=2)
    mn = arr.min(axis=2)
    sat = np.where(mx > 0, (mx - mn) / np.maximum(mx, 1.0), 0.0)
    rgb_m = arr.mean(axis=(0, 1))

    return {
        "im": im,
        "raw_mean": raw_mean,
        "raw_p50": raw_p50,
        "p1": float(np.percentile(luma, 1)),
        "p5": float(np.percentile(luma, 5)),
        "p50": float(np.percentile(luma, 50)),
        "p95": float(np.percentile(luma, 95)),
        "p99": float(np.percentile(luma, 99)),
        "lap_var": lap_var,
        "sobel": sobel,
        "flat_noise": flat_noise,
        "blk_contrast": float(blk.mean()),
        "sat": float(sat.mean()),
        "rg": float(rgb_m[0] / max(rgb_m[1], 1e-6)),
        "bg": float(rgb_m[2] / max(rgb_m[1], 1e-6)),
        "rgb": rgb_m,
    }


def two_frame_sn(jpg1, jpg2):
    """Compute two-frame Signal (cov of HF) & Noise (half diff var) on central crop."""
    a1 = np.asarray(Image.open(jpg1).convert("L"), dtype=np.float32)
    a2 = np.asarray(Image.open(jpg2).convert("L"), dtype=np.float32)
    h, w = a1.shape
    c1 = a1[h // 2 - 500 : h // 2 + 500, w // 2 - 500 : w // 2 + 500]
    c2 = a2[h // 2 - 500 : h // 2 + 500, w // 2 - 500 : w // 2 + 500]
    # Simple 3x3 high-pass (subtract local mean)
    k = lambda x: (
        x[1:-1, 1:-1]
        - (
            x[:-2, :-2] + x[:-2, 1:-1] + x[:-2, 2:]
            + x[1:-1, :-2] + x[1:-1, 1:-1] + x[1:-1, 2:]
            + x[2:, :-2] + x[2:, 1:-1] + x[2:, 2:]
        ) / 9.0
    )
    h1, h2 = k(c1), k(c2)
    sig_hf = float(np.mean(h1 * h2))
    noise_hf = float(0.5 * np.mean((h1 - h2) ** 2))
    # Also RAW two-frame noise for reference
    r1 = read_raw_dng(jpg1[:-4] + ".dng").astype(np.float32)
    r2 = read_raw_dng(jpg2[:-4] + ".dng").astype(np.float32)
    raw_n = float(np.sqrt(0.5 * np.mean((r1[500:1500, 500:1500] - r2[500:1500, 500:1500]) ** 2)))
    return sig_hf, noise_hf, raw_n


def add_banner(im, text):
    out = Image.new("RGB", (im.width, im.height + 44), (20, 20, 20))
    out.paste(im, (0, 44))
    draw = ImageDraw.Draw(out)
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 22)
    except Exception:
        font = ImageFont.load_default()
    draw.text((14, 10), text, fill=(245, 245, 245), font=font)
    return out


def make_grid(panels, out_path):
    w = sum(p.width for p in panels)
    h = max(p.height for p in panels)
    canvas = Image.new("RGB", (w, h), (0, 0, 0))
    x = 0
    for p in panels:
        canvas.paste(p, (x, 0))
        x += p.width
    canvas.save(out_path, quality=94)


def main():
    print("=== A/B QUANTITATIVE COMPARISON ===")
    isos = ["auto", "iso100", "iso200", "iso400", "iso800", "iso1600", "iso3200"]
    auto_ims = []
    iso100_ims = []
    iso800_ims = []

    for iso_tag in isos:
        print(f"\n--- {iso_tag.upper()} ---")
        for var_tag, label in VARIANTS:
            hits = sorted(glob.glob(os.path.join(AB_DIR, f"*{var_tag}_{iso_tag}*.jpg")))
            if not hits:
                print(f"  {label:<28}: MISSING")
                continue
            m = metrics_for_pair(hits[0])
            meta = parse_meta(hits[0][:-4] + ".txt")
            sn_str = ""
            if len(hits) >= 2:
                s_hf, n_hf, r_n = two_frame_sn(hits[0], hits[1])
                sn_str = f" | HF_S={s_hf:5.1f} HF_N={n_hf:4.2f} RAW_N={r_n:4.2f}"
            print(
                f"  {label:<28}: RAWm={m['raw_mean']:5.1f} ISO={meta['iso']:4d} exp={meta['exp_ms']:5.2f}ms | "
                f"p1/5/50/95/99={m['p1']:3.0f}/{m['p5']:3.0f}/{m['p50']:3.0f}/{m['p95']:3.0f}/{m['p99']:3.0f} | "
                f"lap={m['lap_var']:6.1f} sobel={m['sobel']:5.2f} lcon={m['blk_contrast']:5.2f} "
                f"sat={m['sat']:.3f} R/G={m['rg']:.3f} B/G={m['bg']:.3f}{sn_str}"
            )
            if iso_tag == "auto":
                print(f"     CCM={meta['ccm']} | gains={meta['gains']}")
                auto_ims.append((label, m["im"]))
            elif iso_tag == "iso100":
                iso100_ims.append((label, m["im"]))
            elif iso_tag == "iso800":
                iso800_ims.append((label, m["im"]))

    # Render full auto comparison
    if len(auto_ims) == 3:
        panels = [add_banner(im.resize((600, 800), Image.Resampling.LANCZOS), lbl) for lbl, im in auto_ims]
        p_full = os.path.join(AB_DIR, f"{PREFIX}_full_auto.jpg")
        make_grid(panels, p_full)
        make_grid(panels, os.path.join(SCRATCH_DIR, f"{PREFIX}_full_auto.jpg"))

    # Render 100% detail crops at iso100 (exact constant exposure across frames) and iso800
    def find_best_texture_box(im, box_w=800, box_h=800):
        # Find 800x800 region in central 70% with highest gradient energy so we zoom on real scene detail
        gray = np.asarray(im.convert("L"), dtype=np.float32)
        h, w = gray.shape
        best_score, best_box = -1.0, (w // 2 - box_w // 2, h // 2 - box_h // 2)
        for y in range(int(h * 0.2), int(h * 0.75) - box_h, 200):
            for x in range(int(w * 0.15), int(w * 0.85) - box_w, 200):
                sub = gray[y : y + box_h, x : x + box_w]
                gx = np.abs(sub[:, 1:] - sub[:, :-1]).mean()
                gy = np.abs(sub[1:, :] - sub[:-1, :]).mean()
                sc = float(gx + gy)
                if sc > best_score:
                    best_score = sc
                    best_box = (x, y)
        return best_box

    for tag_name, im_list, out_fn in [
        ("ISO100", iso100_ims, f"{PREFIX}_crops_iso100.jpg"),
        ("ISO800", iso800_ims, f"{PREFIX}_crops_iso800.jpg"),
    ]:
        if len(im_list) == 3:
            bx, by = find_best_texture_box(im_list[0][1])
            # Also pick a second complementary box shifted vertically/horizontally
            w, h = im_list[0][1].size
            bx2 = min(max(100, w - 900), (bx + 900) % max(w - 800, 1))
            by2 = min(max(200, h - 1000), by)
            panels = []
            for lbl, im in im_list:
                c1 = im.crop((bx, by, bx + 800, by + 800))
                c2 = im.crop((bx2, by2, bx2 + 800, by2 + 800))
                col = Image.new("RGB", (800, 1600))
                col.paste(c1, (0, 0))
                col.paste(c2, (0, 800))
                panels.append(add_banner(col, f"{lbl} ({tag_name} 100%)"))
            make_grid(panels, os.path.join(AB_DIR, out_fn))
            make_grid(panels, os.path.join(SCRATCH_DIR, out_fn))
            print(f"Saved {out_fn} (boxes ({bx},{by}) and ({bx2},{by2}))")


if __name__ == "__main__":
    main()
