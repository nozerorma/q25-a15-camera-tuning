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

## Profiles (`v1.1`)

1. **`a15_pure` (Pack C, SHA-256 `2d47fc1bbf554dc48e9047b31f46953d7d25ea3c999c68b2a51cd607f2e32945`):** Direct Samsung A15 port (`153,976` B changed in `.rodata` target symbols, `0` bytes outside). Neutral Samsung contrast & color.
2. **`a15_vivid` (Pack E — Crisp & Vivid, `v1.1` default, SHA-256 `a550d61267d5f1270a5f50368c73a41a68da439cf5a05bbd166941cb158cd7d7`):** Evolves `Pack D` (`bb79fe6...`, `+18%` vivid + anti-veil GMA) to fix the A15 ISO 200–400 softness dip and further sharpen edge definition without halos or noise:
   - **ISO 200–400 luma-detail remap:** Shifts `YNR*`, `EE`, and `DM` (`[2, 3, 4, 8, 11, 14, 17, 17]`) so Q25 ISO 200 uses A15 bin 3 (`ISO 160`) and ISO 400 uses A15 bin 4 (`ISO 240`) instead of jumping straight to heavy ISO 480 smoothing, while keeping strict A15 chroma NR (`CNR_*`, `NR3D`, `LDNR`).
   - **Asymmetric anti-halo `EE` tuning:** Boosts `EE_MASTER_GN_NEG` (`1.25×` at ISO 100–800) slightly above `EE_MASTER_GN_POS` (`1.13×–1.15×`), raises `EE_RESP_CLIP` to `56` at ISO 400–1600, and refines ISO 800 coring (`core=6`, `h1..h3=4`) for crisp edges in dim scenes without white ringing halos.
   - **Anti-veil `GMA` + `+24%` white-preserving `CCM`:** Smooth black-toe contrast S-curve (`t = u^1.20`, `y = t / (t + 0.82*(1-t))`) on `GMA`/`GMA_R3`, and Rec.709 `+24%` saturation boost across all 10 `CCM`/`CCM_R3` matrices with every row sum preserved at exact `512` (zero white-balance shift).

## Visual & Quantitative Progression (`Stock` → `Pack C` → `Pack D` → `Pack E v1.1`)

Full tables (`ab4` dusk outdoor + `ab3` clean daylight + `ab2`): [docs/ab_tables.md](docs/ab_tables.md) | Full slot mapping log: [docs/mapping_report.txt](docs/mapping_report.txt)

### Phase 2 — Dusk Outdoor (`ab4`: Stock vs Pack D v1.0 vs Pack E v1.1 Final)

| Variant | Auto ISO / Exp | `p1 / p5 / p50 / p95 / p99` | ISO 200 `HF_S / HF_N / Sobel` | ISO 400 `Lap / Sobel / HF_N` | Auto `Lap / Sobel / LCon / Sat` | Notes |
|---|---|---|---|---|---|---|
| **Stock Q25** | ISO 896, 40.00 ms | 11 / 17 / 95 / 212 / 223 | 35.7 / 31.79 / 12.94 | 1055.1 / 16.02 / 53.55 | 105.7 / 3.63 / 7.98 / 0.243 | Heavy ISO 200–400 color/luma grit (`HF_N=53.55`), then collapses to watercolor smear at ISO 800+ |
| **Pack D (v1.0)** | ISO 750, 50.00 ms | 5 / 7 / 75 / 221 / 226 | 13.7 / 2.57 / 4.31 | 129.1 / 3.37 / 1.75 | 148.8 / 3.92 / 8.53 / 0.280 | Clean & zero-noise, but noticeably soft/waxy at ISO 200–400 |
| **Pack E (v1.1 Final)** | ISO 883, 50.00 ms | **6 / 8 / 75 / 220 / 227** | **25.8 / 10.13 / 7.99** | **203.8 / 5.16 / 4.40** | **161.5 / 4.43 / 9.66 / 0.309** | **+88% ISO 200 detail** & **+53% ISO 400 Sobel** over Pack D, zero halos, crisp shadows (`p5=8`), richer neutral color |

![Phase 2 Full Frame Auto Comparison](comparisons/ab4_full_auto.jpg)

![Phase 2 ISO 200 100% Crops](comparisons/ab4_crops_iso200.jpg)

![Phase 2 ISO 400 100% Crops](comparisons/ab4_crops_iso400.jpg)

![Phase 2 ISO 800 100% Crops](comparisons/ab4_crops_iso800.jpg)

### Phase 1 — Clean Daylight Outdoor (`ab3`: Stock vs Pack C Pure vs Pack D Vivid)

| Variant | Auto ISO / Exp | `p1 / p5 / p50 / p95 / p99` | ISO 100 `HF_S / HF_N` | ISO 800 `HF_S / HF_N` | Sat. Mean (Auto) | Notes |
|---|---|---|---|---|---|---|
| **Stock Q25** | ISO 175, 30.00 ms | 12 / 29 / 105 / 235 / 253 | 45.9 / 65.28 | 11.9 / 8.09 | 0.250 | Heavy low-ISO noise grit (`HF_N=97.88` at ISO 400), grey blacks (`p5=29`), smeared ISO 800+ |
| **Pack C (A15 Pure)** | ISO 192, 30.00 ms | 11 / 19 / 112 / 233 / 245 | 39.5 / 8.23 | 13.6 / 4.68 | 0.223 | Clean texture & recovered highlights, deeper shadows (`p5=17–19`), softer edges at ISO 200–400 |
| **Pack D (v1.0 Vivid)** | ISO 206, 30.00 ms | 9 / 15 / 108 / 234 / 245 | 58.9 / 9.58 | 21.2 / 6.69 | 0.269 | Deepest shadows (`p5=13–15`), **~1.8×–2.5×** real detail at ISO 800–1600 vs stock, vivid neutral colors |

![Daylight Full Frame Comparison](comparisons/ab3_full_auto.jpg)

![Daylight ISO 100 100% Crops](comparisons/ab3_crops_iso100.jpg)

![Daylight ISO 800 100% Crops](comparisons/ab3_crops_iso800.jpg)

*(Initial window-glass baseline `ab2` comparisons are also archived in `comparisons/ab2_*.jpg`.)*

## Installation (KernelSU / Magisk)

1. Download `q25_a15_camera_tuning_v1.1.zip` (`940,035 B`, SHA-256 `747c0fcee6ed88d2b84bd3de07ccc22b4472f733ba76fb396878add8dcac337f`) from the [v1.1 Release](https://github.com/nozerorma/q25-a15-camera-tuning/releases/tag/v1.1).
2. Disable or remove any older `q25_jn1_ynr_iso400` module first.
3. Flash the zip in KernelSU Manager (or Magisk): press **Vol+** (or wait 10s) for **A15 Crisp & Vivid (Pack E, recommended)**, or **Vol-** for **A15 Pure (Pack C)**.
4. Reboot to apply, or switch live anytime as root without rebooting:
   ```sh
   sh /data/adb/modules/q25_jn1_a15_tuning/switch_profile.sh <pure|vivid>
   ```

## Repository Contents

- `patches/`: Compact gzip-9 `Q25P` binary delta patches (`a15_pure.patch.gz` 62,493 B, `a15_vivid.patch.gz` 68,402 B `v1.1` Pack E) targeting stock `s5kjn1_mipi_raw_tuning.so` (`e7ba388e8da485ffdb40b5e33a12d0fcefbd043e1a2ad9276c751fe4186f2265`).
- `scripts/port_a15_tuning.py`: Reproducible extractor/porter from Q25 + A15 firmware dumps (builds Packs A–E).
- `scripts/make_binary_patches.py`: Generates & bit-verifies `Q25P` delta patches (`Pack C Pure` + `Pack E Crisp & Vivid`).
- `scripts/analyze_ab.py`: Quantitative DNG+JPEG analyzer and side-by-side comparison generator.
- `scripts/build_ksu_module.py` + `ksu_module/`: Builds the selectable KernelSU zip (`v1.1`, `Vol+` / timeout = Crisp & Vivid Pack E, `Vol-` = Pure Pack C) with live runtime switcher `switch_profile.sh <pure|vivid>`.

## Remaining Notes

- Selective 3D HSV LUT (`COLOR` / `LCE`) tuning beyond global `CCM` saturation, and dedicated verification of 50 MP Remosaic slots (`sm=1` / `Capture` 4-cell) alongside `q25_50mp`.
