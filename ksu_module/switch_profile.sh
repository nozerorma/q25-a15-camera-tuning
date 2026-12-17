#!/system/bin/sh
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
