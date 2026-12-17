#!/system/bin/sh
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
