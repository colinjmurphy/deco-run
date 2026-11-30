# deco-run

A small CLI utility for running shell commands on compatible TP-Link Deco routers using the device owner's credentials. Built as a companion tool for porting OpenWrt to the TP-Link Deco XE75v3.

Uses the TMP/SSH transport layer vendored and adapted from [mthsg/pydeco-tmp](https://github.com/mthsg/pydeco-tmp) (MIT License), builds on protocol details disclosed in [CPlusPlus17/deco-filepush-disclosure](https://github.com/CPlusPlus17/deco-filepush-disclosure).

## Requirements

* [uv](https://docs.astral.sh/uv/) (recommended — `deco-run.py` includes PEP 723 inline script metadata and will run directly), **or**
* Python 3.12+ with `paramiko >= 3.4`

## Usage

With `uv` installed:

```bash
./deco-run.py --host 192.168.68.1 --email you@example.com "uname -a"
```

Or with Python directly:

```bash
python3 deco-run.py --host 192.168.68.1 --email you@example.com "uname -a"
```

### Options

| Flag | Default | Description |
| :--- | :--- | :--- |
| `command` | *(required)* | Shell command line to run on the device |
| `--host` | `192.168.68.1` | Target Deco IP address or hostname |
| `--port` | `20001` | Target SSH port |
| `--email` | *(required)* | Deco owner email address |
| `--password-stdin` | *(interactive prompt)* | Read the password from the first line of stdin |

For non-interactive use:

```bash
uvx keyring set deco you@example.com
```

Then pipe it in through `--password-stdin`:

```bash
uvx keyring get deco you@example.com | ./deco-run.py --host 192.168.68.1 --email you@example.com --password-stdin "cat /proc/mtd"
```

## Tested Hardware

* TP-Link Deco XE75v3

## Credits

This tool relies on previously disclosed research and implementations:

* [mthsg/pydeco-tmp](https://github.com/mthsg/pydeco-tmp)
* [CPlusPlus17/deco-filepush-disclosure](https://github.com/CPlusPlus17/deco-filepush-disclosure)
* [Untangling the Knot: Breaking Access Control in Home Wireless Mesh Networks (TP-Link)](https://untanglingthekn0t.com/TP-Link/)

## License

[MIT](LICENSE)
