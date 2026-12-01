# deco-run

A small CLI utility for running shell commands on compatible TP-Link Deco routers using the device owner's credentials. Built as a companion tool for porting OpenWrt to the TP-Link Deco XE75v3.

Uses the TMP/SSH transport layer vendored and adapted from [mthsg/pydeco-tmp](https://github.com/mthsg/pydeco-tmp) (MIT License), builds on protocol details disclosed in [CPlusPlus17/deco-filepush-disclosure](https://github.com/CPlusPlus17/deco-filepush-disclosure).

## Requirements

* [uv](https://docs.astral.sh/uv/) (recommended — `deco-run.py` includes PEP 723 inline script metadata and will run directly), **or**
* Python 3.12+ with `paramiko >= 3.4`

## Usage

The tool has three subcommands — `run`, `get`, and `put`. The connection flags
come first, before the subcommand, so they factor out into a shorthand:

```bash
R="./deco-run.py --host 192.168.68.1 --email you@example.com"

# Run a shell command and print its output
$R run "uname -a"

# Run a long command: launch it, wait for it, print its output, exit with its
# status. `run` normally returns ~1s after launch, before a long command ends.
$R run --wait "sleep 20; echo done"

# Read a file from the device (to stdout, or to a local path)
$R get /proc/mtd
$R get /etc/config/network network.cfg

# Write a local file to the device (- reads from stdin)
$R put ./firmware.bin /tmp/firmware.bin
```

Or with Python directly, e.g. `python3 deco-run.py --email you@example.com run "uname -a"`.

### Options

The connection flags are global and precede the subcommand:

| Flag | Default | Description |
| :--- | :--- | :--- |
| `--host` | `192.168.68.1` | Target Deco IP address or hostname |
| `--port` | `20001` | Target SSH port |
| `--email` | *(required)* | Deco owner email address |
| `--password-stdin` | *(interactive prompt)* | Read the password from the first line of stdin |

Per-subcommand positional arguments:

| Subcommand | Arguments | Description |
| :--- | :--- | :--- |
| `run` | `command` | Shell command line to run on the device (`--wait` to block until it finishes and exit with its status; `--poll`/`--timeout` tune the wait) |
| `get` | `remote [local]` | Device file to read; optional local destination (default: stdout) |
| `put` | `local remote` | Local source file (`-` for stdin) and device destination |

For non-interactive use:

```bash
uvx keyring set deco you@example.com
```

Then pipe it in through `--password-stdin`:

```bash
uvx keyring get deco you@example.com | ./deco-run.py --email you@example.com --password-stdin run "cat /proc/mtd"
```

## Installing OpenWrt

Scripts that install OpenWrt into the Deco's inactive firmware slot — pushed to
the device with `put` and executed with `run` — are in [`openwrt/`](openwrt/).

## Tested Hardware

* TP-Link Deco XE75v3

## Credits

This tool relies on previously disclosed research and implementations:

* [mthsg/pydeco-tmp](https://github.com/mthsg/pydeco-tmp)
* [CPlusPlus17/deco-filepush-disclosure](https://github.com/CPlusPlus17/deco-filepush-disclosure)
* [Untangling the Knot: Breaking Access Control in Home Wireless Mesh Networks (TP-Link)](https://untanglingthekn0t.com/TP-Link/)

## License

[MIT](LICENSE)
