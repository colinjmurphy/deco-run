#!/bin/sh
# deco-flash.sh - install an OpenWrt factory image into the inactive firmware
# slot of a stock TP-Link Deco XE75 v3, from the stock firmware's root shell.
#
# This runs ON THE DECO (BusyBox ash), launched from your PC with deco-run.
# ubiformat and the ~13 MB download take minutes, so launch it with `run --wait`
# (deco-run then waits for it, prints its output, and exits with its status):
#
#   R="./deco-run.py --email <tp-link-id> --host <deco-ip>"
#   $R put openwrt/deco-flash.sh /tmp/deco-flash.sh
#
#   # dry run (no writes): download + verify the image, choose the slot
#   $R run --wait 'sh /tmp/deco-flash.sh -u http://<pc-ip>:8000/f.ubi -m <md5>'
#   # flash the inactive slot and switch the boot slot to it (no reboot):
#   $R run --wait 'sh /tmp/deco-flash.sh -u http://<pc-ip>:8000/f.ubi -m <md5> -y -s'
#   # then, once you've read the log above, reboot into OpenWrt yourself:
#   $R run 'reboot'
#
# Safety: this script never reboots, never writes the slot stock is running
# from, and never alters your source image (it pads a copy). A real write (-y)
# requires -m MD5, so a truncated or wrong download can't reach flash.

set -eu

MIN_SIZE=1048576   # 1 MiB. A real factory image is ~13 MB; an HTTP error page is tiny.

URL=
FILE=
WANT_MD5=
DO_WRITE=0
DO_SWITCH=0

usage() {
	cat >&2 <<EOF
usage: sh deco-flash.sh (-u URL | -f FILE) [-m MD5] [-y] [-s]
  -u URL      download the factory .ubi from this URL (BusyBox wget)
  -f FILE     use an image already on the device instead of downloading
  -m MD5      expected md5sum; required for -y (guards against a bad download)
  -y          write the image to the INACTIVE slot (needs -m; default is a dry run)
  -s          after a verified write, switch the boot slot to it (still no reboot)
Without -y this is a dry run: it downloads, verifies and chooses the slot, but
writes nothing.
EOF
	exit 2
}

while getopts u:f:m:ysh opt; do
	case "$opt" in
	u) URL=$OPTARG ;;
	f) FILE=$OPTARG ;;
	m) WANT_MD5=$OPTARG ;;
	y) DO_WRITE=1 ;;
	s) DO_SWITCH=1 ;;
	*) usage ;;
	esac
done

# --- 0. check the arguments make sense -------------------------------------
[ -n "$URL" ] || [ -n "$FILE" ] || { echo "need an image: -u URL or -f FILE" >&2; usage; }
[ -n "$URL" ] && [ -n "$FILE" ] && { echo "give -u or -f, not both" >&2; exit 2; }
if [ "$DO_WRITE" -eq 1 ]; then
	[ -n "$WANT_MD5" ] || { echo "-y needs -m MD5 (refusing to write an unverified image)" >&2; exit 2; }
fi
[ "$DO_SWITCH" -eq 1 ] && [ "$DO_WRITE" -eq 0 ] && { echo "-s needs -y (switch only after a verified write)" >&2; exit 2; }

# --- 1. fetch and verify the image -----------------------------------------
IMG=${FILE:-/tmp/deco-openwrt.ubi}
if [ -n "$URL" ]; then
	echo ">> downloading $URL"
	rm -f "$IMG"
	wget -O "$IMG" "$URL"
fi
[ -s "$IMG" ] || { echo "image '$IMG' is missing or empty" >&2; exit 1; }
SIZE=$(wc -c < "$IMG")
[ "$SIZE" -ge "$MIN_SIZE" ] || { echo "image is only $SIZE bytes (< $MIN_SIZE); wrong URL?" >&2; exit 1; }
MD5=$(md5sum "$IMG" | cut -d' ' -f1)
echo ">> image  : $IMG ($SIZE bytes, md5 $MD5)"
if [ -n "$WANT_MD5" ] && [ "$MD5" != "$WANT_MD5" ]; then
	echo "md5 mismatch: expected $WANT_MD5" >&2
	exit 1
fi

# --- 2. choose the inactive slot, and refuse the running one ---------------
mtd_num_for() {   # mtd number of the partition named $1, from /proc/mtd
	awk -v want="\"$1\"" '$NF == want { sub(/^mtd/, "", $1); sub(/:$/, "", $1); print $1; exit }' /proc/mtd
}

idx=$(fw_printenv tp_boot_idx 2>/dev/null | cut -d= -f2)
case "$idx" in
0) target_name=rootfs_1; new_idx=1 ;;   # stock boots rootfs   -> install into rootfs_1
1) target_name=rootfs;   new_idx=0 ;;   # stock boots rootfs_1 -> install into rootfs
*) echo "could not read tp_boot_idx (got '${idx:-}')" >&2; exit 1 ;;
esac

target_mtd=$(mtd_num_for "$target_name")
[ -n "$target_mtd" ] || { echo "no mtd partition named '$target_name'" >&2; exit 1; }

for m in $(cat /sys/class/ubi/ubi*/mtd_num 2>/dev/null); do
	[ "$m" = "$target_mtd" ] && { echo "REFUSING: target mtd$target_mtd is the active (mounted) slot" >&2; exit 1; }
done

echo ">> boot slot tp_boot_idx=$idx; inactive slot = $target_name (/dev/mtd$target_mtd)"

# --- 3. stop here unless -y (a dry run is read-only) -----------------------
if [ "$DO_WRITE" -ne 1 ]; then
	echo ">> DRY RUN ok: image verified and slot chosen. Add  -y -m $MD5  to write."
	exit 0
fi

# --- 4. write the image to the inactive slot -------------------------------
# TP-Link's ubiformat takes the length from -S and needs the file to be longer
# than -o + -S, so we write a padded COPY and leave the source image untouched.
WORK=/tmp/deco-flash.img
rm -f "$WORK"
cp "$IMG" "$WORK"
head -c 16 /dev/zero >> "$WORK"
echo ">> writing /dev/mtd$target_mtd ($SIZE bytes) -- do not power off"
ubiformat "/dev/mtd$target_mtd" -y -f "$WORK" -o 0 -S "$SIZE"
rm -f "$WORK"

# --- 5. verify the written volumes -----------------------------------------
d=9
while [ -e "/sys/class/ubi/ubi$d" ]; do d=$((d + 1)); done
echo ">> verifying: attaching mtd$target_mtd as ubi$d"
ubiattach -m "$target_mtd" -d "$d"
vols=$(ubinfo -d "$d" -a | awk -F'[ ,]+' '/Name:/ { print $NF }' | sort | tr '\n' ' ')
ubidetach -d "$d" 2>/dev/null || true   # may print "cannot remove"; it detaches anyway
echo ">> volumes: $vols"
for want in kernel rootfs rootfs_data; do
	case " $vols " in
	*" $want "*) ;;
	*) echo "verification FAILED: volume '$want' missing" >&2; exit 1 ;;
	esac
done
echo ">> write verified in $target_name"

# --- 6. switch the boot slot (only with -s; still no reboot) ---------------
if [ "$DO_SWITCH" -eq 1 ]; then
	fw_setenv tp_boot_idx "$new_idx"
	got=$(fw_printenv tp_boot_idx 2>/dev/null | cut -d= -f2)
	[ "$got" = "$new_idx" ] || { echo "failed to set tp_boot_idx=$new_idx (got '$got')" >&2; exit 1; }
	echo ">> boot slot switched to tp_boot_idx=$new_idx. Reboot to start OpenWrt:  deco-run ... run 'reboot'"
else
	echo ">> inactive slot written but NOT selected. To boot OpenWrt:"
	echo "     fw_setenv tp_boot_idx $new_idx   (then  deco-run ... run 'reboot')"
fi
echo ">> SUCCESS"
