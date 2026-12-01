# Installing OpenWrt on the TP-Link Deco XE75 v3

`deco-flash.sh` runs **on the Deco**, not on your PC. You `put` it to the device
with [deco-run](../README.md), then run it with `run --wait`. It automates the
tested install procedure: slot detection, image download + verify, `ubiformat`,
UBI verification, and the boot-slot switch.

> The stock web UI, the Deco app and the U-Boot recovery page accept only
> TP-Link-signed images, so OpenWrt is installed from a root shell on the stock
> firmware. The Deco has two firmware slots — `rootfs` (mtd11) and `rootfs_1`
> (mtd12). U-Boot boots the one `tp_boot_idx` selects and falls back to the
> other. OpenWrt goes into the **inactive** slot, so stock stays in place until
> your first sysupgrade.

The script stops before anything destructive unless you ask for it, and it
**never reboots** — rebooting is always a separate step you run yourself:

| Invocation | Does |
| :--- | :--- |
| `deco-flash.sh -u URL -m MD5` | **Dry run**: download + verify the image, choose the slot. No writes. |
| `deco-flash.sh -u URL -m MD5 -y` | **Flash**: write + verify the inactive slot. Boot slot unchanged. |
| `deco-flash.sh -u URL -m MD5 -y -s` | **Flash + switch**: also point `tp_boot_idx` at the new slot. Still no reboot. |

A real write (`-y`) **requires `-m MD5`**, so a truncated or wrong download can
never reach flash, and the script pads a *copy* of the image — your source file
is never altered.

> **Why `run --wait`:** plain `run` returns about a second after launching a
> command — *before* a long one (a 13 MB download, `ubiformat`) finishes. `run
> --wait` launches the script detached, polls until it exits, then prints its
> whole output and exits with its status. So a `0` exit from `deco-run` means
> the script succeeded; non-zero means it stopped (the output says why).

## 1. Push the script

Set a shorthand for the connection (flags come before the subcommand), then push
the script to the device:

```bash
R="./deco-run.py --email <tp-link-id> --host <deco-ip>"

$R put openwrt/deco-flash.sh /tmp/deco-flash.sh
```

## 2. Serve the factory image

The factory image is ~13 MB — too big for `deco-run put` (its transport frames
cap at 64 KB), so the Deco fetches it over HTTP. From the directory holding the
build output:

```bash
cp openwrt-qualcommax-ipq50xx-tplink_deco-xe75-v3-squashfs-factory.ubi f.ubi
md5sum f.ubi                       # note this for -m below
python3 -m http.server 8000        # leave running; <pc-ip> must be reachable from the Deco
```

## 3. Dry run, then flash

Always dry-run first (downloads and verifies the image, no writes):

```bash
$R run --wait 'sh /tmp/deco-flash.sh -u http://<pc-ip>:8000/f.ubi -m <md5>'
```

When the dry run looks right, flash for real and switch the boot slot:

```bash
$R run --wait 'sh /tmp/deco-flash.sh -u http://<pc-ip>:8000/f.ubi -m <md5> -y -s'
```

Omit `-s` to write the slot but keep booting stock; the script then prints the
`fw_setenv tp_boot_idx …` line to run when you're ready.

## 4. Reboot into OpenWrt

Once the flash output shows `SUCCESS` and the slot is switched, reboot the Deco
yourself. `run` (not `--wait`) is right here — the reboot drops the connection,
so deco-run may report an error, which is expected:

```bash
$R run 'reboot'
```

## 5. First OpenWrt boot

OpenWrt comes up at **192.168.1.1** on jacks 2 and 3 (jack 1 is WAN). The radios
reject the default country `00`, so set a real one and reboot. This runs on
OpenWrt (serial console or `ssh root@192.168.1.1`), **not** through deco-run:

```bash
uci set wireless.radio0.country=US
uci set wireless.radio1.country=US
uci set wireless.radio2.country=US
uci commit wireless
reboot
```

Later sysupgrades write the *other* slot, so your first sysupgrade replaces the
stock firmware.

## Reverting to stock

Reverting is a hardware-button + U-Boot-recovery procedure with no device-shell
step, so there is no script for it:

1. Download a stock firmware image, **1.3.1 Build 20251023 or older** (the
   recovery page rejects 1.5.0+).
2. Set your PC to `192.168.0.2/24`.
3. Hold the reset button while plugging in the Deco, until the light turns
   purple — this is the U-Boot web recovery page.
4. Upload the `.bin` at `http://192.168.0.1`.
