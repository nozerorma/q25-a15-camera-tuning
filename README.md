# Zinwa Q25 — Samsung Galaxy A15 Camera ISP Tuning Port

Porting the **Samsung Galaxy A15 4G (`SM-A155F`)** MediaTek ISP 6s tuning tables onto the **Zinwa Q25 (`q20_v12_factory`)** — two devices sharing the **MT6789 (Helio G99)** SoC and **Samsung ISOCELL JN1 (`s5kjn1_mipi_raw`)** 50 MP main sensor.

## Why This Works (Binary Proof)

The Q25's stock `s5kjn1_mipi_raw_tuning.so` reuses untuned/template NR, EE, DM, and COLOR tables (several byte-identical to the front `imx111` 8 MP sensor), resulting in washed-out black levels, clipped highlights, low-ISO sharpening grit, and sudden smearing at ISO 800+.

Inspection of `s5kjn1_mipi_raw_tuning.so` and `s5kjn1_mipi_raw_IdxMgr.so` from both devices proves:
- **100% struct layout compatibility** across all 27 targeted ISP 6s modules (`YNR=208B`, `YNR_TBL=1024B`, `EE=136B`, `DM=96B`, `CNR_CNR=116B`, `NR3D=132B`, `LDNR=124B`, `HFG=116B`, `LCE=4816B`, `DCE=3804B`, `LTM=1748B`, `GMA=3384B`, `COLOR=38640B`, `CCM=2256B`, etc.).
- Samsung's larger tables (`3744B` vs `1664B` for `YNR`, `2448B` vs `1088B` for `EE`) are **not** a newer struct layout — they simply pack **18 ISO bins** (`ISO_GROUP[1]`: `[20, 40, 80, 160, 240, 320, 480, 640, 800, 960, 1280, 1600, 1920, 2560, 3200, 4000, 5000, 6000]`) instead of the Q25's **8 or 12 ISO bins** (`[100, 200, 400, 800, 1600, 3200, 6400, 9600, ...]`).
- By decoding both devices' `IdxMask` tables from `s5kjn1_mipi_raw_IdxMgr.so` + `libmtkcam_mapping_mgr.so`, each Q25 scenario slot (`Capture`, `Preview`, `Video`, `MFNR`, `FD`, `Flash`, `HDR`) maps canonically to its Samsung A15 counterpart and remaps the 18 A15 ISO bins onto the Q25's 8/12 bins.

### What Is Ported vs Kept Native

- **Ported from Samsung A15:**
  - **Definition & Denoising:** `YNR`, `YNR_TBL`, `YNR_LCE_LINK`, `YNR_FD`, `EE`, `DM`, `CNR_CNR`, `CNR_CCR`, `CNR_ABF`, `NR3D`, `LDNR`, `HFG`, `AD_NR`, `MSYUV`, `SW_MSF`, `MFNR`, `BSS`
  - **Tone & Color:** `LCE`, `DCE`, `LTM`, `GMA`, `GMA_R3`, `COLOR`, `COLOR_PARAM`, `CA_LTM`, `CCM`, `CCM_R3`
- **Kept Q25-native (hardware/optics-specific):**
  - `AWB`, `AE`, `AF`, `Flash_*`, `OBC*`, `BPC_*`, `AIAWB_*`, `P1GGM`, `HLR`, `ClearZoom`

## Profiles

1. **`a15_pure` (Pack C):** Direct Samsung A15 port (`153,976` B changed in `.rodata` target symbols, `0` bytes outside). Neutral Samsung contrast & color.
2. **`a15_vivid` (Pack D):** Built on `a15_pure` with:
   - Smooth anti-veil black-toe + contrast S-curve on all `GMA` / `GMA_R3` 10-bit LUTs (`t = u^1.20`, `y = t / (t + 0.82*(1-t))`) to counteract optical haze and lack of OneUI post-processing.
   - White-preserving `+18%` Rec.709 saturation boost on all `CCM` / `CCM_R3` 3×3 matrices (row sums preserved at exact `512`).

## Visual & Quantitative A/B Comparison (Clean Outdoor, No Window Glass)

Full tables (`ab3` window-free + `ab2`): [docs/ab_tables.md](docs/ab_tables.md) | Full slot mapping log: [docs/mapping_report.txt](docs/mapping_report.txt)

| Variant | Auto ISO / Exp | `p1 / p5 / p50 / p95 / p99` | ISO 100 `HF_S / HF_N` | ISO 800 `HF_S / HF_N` | Sat. Mean (Auto) | Notes |
|---|---|---|---|---|---|---|
| **Stock Q25** | ISO 175, 30.00 ms | 12 / 29 / 105 / 235 / 253 | 45.9 / 65.28 | 11.9 / 8.09 | 0.250 | Heavy low-ISO noise grit (`HF_N=97.88` at ISO 400), grey blacks (`p5=29`), smeared ISO 800+ |
| **Pack C (A15 Pure)** | ISO 192, 30.00 ms | 11 / 19 / 112 / 233 / 245 | 39.5 / 8.23 | 13.6 / 4.68 | 0.223 | Clean texture & recovered highlights, deeper shadows (`p5=17–19`), softer edges at ISO 200–400 |
| **Pack D (A15 + Dehaze/Vivid)** | ISO 206, 30.00 ms | **9 / 15 / 108 / 234 / 245** | **58.9 / 9.58** | **21.2 / 6.69** | **0.269** | Deepest shadows (`p5=13–15`), **~1.8×–2.5×** real detail at ISO 800–1600 vs stock, vivid neutral colors |

### Full Frame (`auto`, no window glass)
![Full Frame Comparison](comparisons/ab3_full_auto.jpg)

### 100% Detail Crops — ISO 100 (no window glass)
![ISO 100 100% Crops](comparisons/ab3_crops_iso100.jpg)

### 100% Detail Crops — ISO 800 (no window glass)
![ISO 800 100% Crops](comparisons/ab3_crops_iso800.jpg)

## Repository Contents

- `patches/`: Compact gzip-9 `Q25P` binary delta patches (`a15_pure.patch.gz` 61 KB, `a15_vivid.patch.gz` 68 KB) targeting stock `s5kjn1_mipi_raw_tuning.so` (`e7ba388e8da485ffdb40b5e33a12d0fcefbd043e1a2ad9276c751fe4186f2265`).
- `scripts/port_a15_tuning.py`: Reproducible extractor/porter from Q25 + A15 firmware dumps.
- `scripts/make_binary_patches.py`: Generates & bit-verifies `Q25P` delta patches.
- `scripts/analyze_ab.py`: Quantitative DNG+JPEG analyzer and side-by-side comparison generator.
- `scripts/build_ksu_module.py` + `ksu_module/`: Builds the selectable KernelSU zip (`Vol+` / timeout = Vivid, `Vol-` = Pure) with live runtime switcher `switch_profile.sh <pure|vivid>`.

## Phase 2 Tuning Roadmap

- Tune `EE` (edge enhancement overshoot/gain curves per frequency band) for even cleaner micro-edge crispness without ringing.
- Selective 3D LUT tuning inside `COLOR` (greens/foliage and skin-tone protection) beyond global `CCM` saturation.
- Dedicated verification & tuning of 50 MP Remosaic slots (`sm=1` / `Capture` 4-cell) alongside `q25_50mp`.
