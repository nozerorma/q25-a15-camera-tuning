#!/usr/bin/env python3
"""
Build the unified selectable KernelSU module zip for Zinwa Q25 Samsung A15 camera tuning:
  - Bundles both profiles: profiles/a15_pure.so (Pack C) and profiles/a15_vivid.so (Pack E v1.1)
  - customize.sh offers volume-key selection (Vol+ / timeout = Crisp & Vivid, Vol- = Pure)
  - switch_profile.sh lets the user switch between pure and vivid live at any time
"""

import hashlib
import os
import shutil
import zipfile

OUT_DIR = "/media/miguel/phd/backup/q25_fw_work/a15_port"
PURE_SO = os.path.join(OUT_DIR, "pack_C_with_ccm.so")
VIVID_SO = os.path.join(OUT_DIR, "pack_E_a15_crisp_vivid.so")
ZIP_PATH = os.path.join(OUT_DIR, "q25_a15_camera_tuning_v1.1.zip")

MODULE_PROP = """id=q25_jn1_a15_tuning
name=Q25 JN1 Samsung A15 Camera Tuning
version=v1.1
versionCode=2
author=nozerorma
description=Zinwa Q25 (S5KJN1/MT6789): Ports Samsung Galaxy A15 ISP tuning tables (YNR/EE/DM/CNR/NR3D/LDNR/HFG/LCE/DCE/LTM/GMA/COLOR/CCM). Supports selecting A15 Pure (Pack C) or A15 Crisp & Vivid (Pack E) via volume keys during install or switch_profile.sh.
"""

CUSTOMIZE_SH = """#!/system/bin/sh
HW=$(getprop ro.hardware)
DEV=$(getprop ro.product.device)
BOARD=$(getprop ro.board.platform)
ui_print "- Device: $DEV (hardware=$HW, platform=$BOARD)"
case "$HW:$BOARD:$DEV" in
  *mt6789*|*Q25*|*q25*) ;;
  *) abort "! Unsupported device ($DEV / $HW / $BOARD). Expected Zinwa Q25 / mt6789." ;;
esac

LIB=/vendor/lib64/s5kjn1_mipi_raw_tuning.so
if [ ! -f "$LIB" ]; then
  abort "! Missing $LIB"
fi
SZ=$(wc -c < "$LIB" 2>/dev/null)
if [ "$SZ" != "3233264" ]; then
  abort "! Unexpected $LIB size ($SZ bytes, expected 3233264). Aborting."
fi

for CONFLICT in q25_jn1_ynr_iso400 q25_jn1_a15_tuning_packC q25_jn1_a15_tuning_packD q25_jn1_a15_tuning_packE; do
  MDIR="/data/adb/modules/$CONFLICT"
  if [ -d "$MDIR" ] && [ ! -f "$MDIR/disable" ] && [ ! -f "$MDIR/remove" ]; then
    ui_print "! WARNING: Conflicting module '$CONFLICT' is currently enabled!"
    ui_print "! Please disable or remove '$CONFLICT' in KernelSU Manager before rebooting."
  fi
done

ui_print "- Select camera tuning profile (10s timeout -> A15 Crisp & Vivid):"
ui_print "  [Vol+] A15 Crisp & Vivid (Pack E, recommended: deeper blacks, sharper ISO 200-400 edges, +24% color)"
ui_print "  [Vol-] Samsung A15 Pure (Pack C: neutral Samsung A15 contrast & color)"

TMP_SEL="/dev/tmp/q25_a15_sel.$$"
mkdir -p /dev/tmp 2>/dev/null
rm -f "$TMP_SEL"
timeout 10 sh -c 'getevent -lq 2>/dev/null | while read -r line; do
  case "$line" in
    *KEY_VOLUMEUP*DOWN*) echo vivid; break ;;
    *KEY_VOLUMEDOWN*DOWN*) echo pure; break ;;
  esac
done' > "$TMP_SEL" 2>/dev/null
SEL=$(cat "$TMP_SEL" 2>/dev/null)
rm -f "$TMP_SEL"

if [ "$SEL" = "pure" ]; then
  PROFILE="pure"
  SRC="$MODPATH/profiles/a15_pure.so"
  ui_print "- Selected: Samsung A15 Pure (Pack C)"
else
  PROFILE="vivid"
  SRC="$MODPATH/profiles/a15_vivid.so"
  ui_print "- Selected: A15 Crisp & Vivid (Pack E)"
fi

mkdir -p "$MODPATH/system/vendor/lib64"
cp "$SRC" "$MODPATH/system/vendor/lib64/s5kjn1_mipi_raw_tuning.so" || abort "! Failed to copy $SRC"
echo "$PROFILE" > "$MODPATH/active_profile"

set_perm_recursive "$MODPATH/system/vendor" 0 0 0755 0644 u:object_r:vendor_file:s0
set_perm "$MODPATH/switch_profile.sh" 0 0 0755
ui_print "- Installed! Reboot to apply."
ui_print "- Switch anytime via: sh /data/adb/modules/q25_jn1_a15_tuning/switch_profile.sh <pure|vivid>"
"""

SWITCH_PROFILE_SH = """#!/system/bin/sh
# Switch active Samsung A15 camera tuning profile on Zinwa Q25 live without rebooting.
MODDIR="${0%/*}"
MODE="$1"

case "$MODE" in
  pure|vivid) ;;
  *)
    CUR=$(cat "$MODDIR/active_profile" 2>/dev/null || echo "unknown")
    echo "Current profile: $CUR"
    echo "Usage: sh $MODDIR/switch_profile.sh <pure|vivid>"
    exit 1
    ;;
esac

SRC="$MODDIR/profiles/a15_${MODE}.so"
DST="$MODDIR/system/vendor/lib64/s5kjn1_mipi_raw_tuning.so"
LIVE="/vendor/lib64/s5kjn1_mipi_raw_tuning.so"

if [ ! -f "$SRC" ]; then
  echo "Missing profile binary: $SRC"
  exit 1
fi

stop camerahalserver 2>/dev/null
stop cameraserver 2>/dev/null
cp "$SRC" "$DST" || exit 1
chmod 644 "$DST"
chcon u:object_r:vendor_file:s0 "$DST" 2>/dev/null
umount "$LIVE" 2>/dev/null
mount --bind "$DST" "$LIVE" 2>/dev/null || true
echo "$MODE" > "$MODDIR/active_profile"
start camerahalserver 2>/dev/null
sleep 1
start cameraserver 2>/dev/null
echo "Switched Q25 camera tuning to: $MODE ($(sha256sum "$LIVE" | cut -d' ' -f1))"
"""


def main():
    stage = os.path.join(OUT_DIR, "_stage_unified_ksu")
    if os.path.exists(stage):
        shutil.rmtree(stage)
    os.makedirs(os.path.join(stage, "profiles"), exist_ok=True)
    os.makedirs(os.path.join(stage, "system", "vendor", "lib64"), exist_ok=True)

    shutil.copy2(PURE_SO, os.path.join(stage, "profiles", "a15_pure.so"))
    shutil.copy2(VIVID_SO, os.path.join(stage, "profiles", "a15_vivid.so"))
    # Default fallback in system/vendor/lib64 if someone extracts manually
    shutil.copy2(VIVID_SO, os.path.join(stage, "system", "vendor", "lib64", "s5kjn1_mipi_raw_tuning.so"))

    with open(os.path.join(stage, "module.prop"), "w") as f:
        f.write(MODULE_PROP)
    with open(os.path.join(stage, "customize.sh"), "w") as f:
        f.write(CUSTOMIZE_SH)
    with open(os.path.join(stage, "switch_profile.sh"), "w") as f:
        f.write(SWITCH_PROFILE_SH)
    with open(os.path.join(stage, "active_profile"), "w") as f:
        f.write("vivid\n")

    with zipfile.ZipFile(ZIP_PATH, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for root, _, files in os.walk(stage):
            for fn in sorted(files):
                full = os.path.join(root, fn)
                rel = os.path.relpath(full, stage)
                zf.write(full, rel)

    shutil.rmtree(stage)
    sha = hashlib.sha256(open(ZIP_PATH, "rb").read()).hexdigest()
    print(f"Created {ZIP_PATH} ({os.path.getsize(ZIP_PATH)} B) sha256={sha}")


if __name__ == "__main__":
    main()
