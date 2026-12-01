#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = [
#     "paramiko>=3.4",
# ]
# ///
"""Run a shell command on a compatible TP-Link Deco router over TMP/SSH.

The TMP/SSH transport layer below is vendored and adapted from
https://github.com/mthsg/pydeco-tmp (src/pydeco/transport.py),
Copyright (c) 2026 mthsg, licensed under the MIT License.
"""

import argparse
import contextlib
import getpass
import hashlib
import itertools
import json
import socket
import struct
import sys
import time
import uuid
import zlib
from collections.abc import Iterator
from dataclasses import dataclass
from enum import IntEnum
from typing import Any, Self

import paramiko

# ---------------------------------------------------------------------------
# Transport (vendored/adapted from mthsg/pydeco-tmp, MIT License)
# ---------------------------------------------------------------------------

TMP_PORT = 20001
TMP_LOCAL = ("127.0.0.1", 20002)

CRC_PLACEHOLDER = 0x5A6B7C8D
VER_BIZ = 2


class TmpType(IntEnum):
    CONNECT_ACK = 2
    KEEPALIVE = 4
    DATA = 5


class PacketType(IntEnum):
    PUSH = 2
    PUSH_ACK = 3
    PULL = 4
    RESP = 5


class Opcode(IntEnum):
    ALLOC = 0x0001
    FILE_READ = 0x00F0
    FILE_WRITE = 0xC456
    RUN_COMMAND = 0xC505


_TMP5_HEAD = struct.Struct(">BBBBHBBII")
_BIZ_HEAD = struct.Struct(">BBHBBHIII")


@dataclass(frozen=True, slots=True)
class _BizPacket:
    ptype: int
    err: int
    txid: int
    total: int
    body: bytes


class DecoTransport:
    """A TMP/SSH session to a Deco router."""

    def __init__(self, channel: paramiko.Channel) -> None:
        self._chan = channel
        self._seq = itertools.count(1)  # TMP sequence, starts at 1
        self._txid = itertools.count(0)  # business txid, starts at 0

    @classmethod
    @contextlib.contextmanager
    def connect(
        cls,
        host: str,
        email: str,
        password: str,
        port: int = TMP_PORT,
        timeout: float = 5.0,
    ) -> Iterator[Self]:
        """Open SSH, authenticate (one attempt), allocate the session token, and yield a transport."""
        with (
            socket.create_connection((host, port), timeout=timeout) as sock,
            paramiko.Transport(sock) as tr,
        ):
            tr.banner_timeout = timeout
            tr.start_client(timeout=timeout)
            user = hashlib.sha1(email.encode()).hexdigest()
            tr.auth_timeout = timeout
            tr.auth_password(user, password, fallback=False)
            with tr.open_channel("direct-tcpip", TMP_LOCAL, ("127.0.0.1", 0), timeout=timeout) as chan:
                # No request timeout: a command such as ubiformat can run for minutes
                chan.settimeout(None)
                transport = cls(chan)
                transport.request(Opcode.ALLOC)
                yield transport

    # -- framing -------------------------------------------------------------

    @staticmethod
    def _tmp5(payload: bytes, seq: int) -> bytes:
        frame = bytearray(_TMP5_HEAD.pack(1, 1, TmpType.DATA, 0, len(payload), 0, 0, seq, CRC_PLACEHOLDER) + payload)
        frame[12:16] = zlib.crc32(frame).to_bytes(4, "big")
        return bytes(frame)

    @staticmethod
    def _biz(opcode: int, ptype: PacketType, body: bytes, txid: int, offset: int = 0) -> bytes:
        return _BIZ_HEAD.pack(1, VER_BIZ, opcode, ptype, 0, txid, zlib.crc32(body), len(body), offset) + body

    def _send(self, opcode: int, ptype: PacketType, txid: int, body: bytes = b"", offset: int = 0) -> None:
        self._chan.sendall(self._tmp5(self._biz(opcode, ptype, body, txid, offset), next(self._seq)))

    def _recvn(self, n: int) -> bytes:
        buf = bytearray()
        while len(buf) < n:
            chunk = self._chan.recv(n - len(buf))
            if not chunk:
                raise ValueError(f"channel closed (received {len(buf)}/{n} bytes)")
            buf.extend(chunk)
        return bytes(buf)

    def _read_tmp5(self) -> bytes:
        """Read the next TMP packet; answer keep-alives (type 4), return the type-5 payload."""
        while True:
            head = self._recvn(4)
            typ = head[2]
            if typ == TmpType.KEEPALIVE:  # keep-alive: echo it back
                self._chan.sendall(bytes((1, 1, TmpType.KEEPALIVE, 0)))
                continue
            if typ == TmpType.CONNECT_ACK:  # stray connection ACK: ignore
                continue
            if typ == TmpType.DATA:
                rest = self._recvn(12)
                length = int.from_bytes(rest[0:2], "big")
                if length < _BIZ_HEAD.size:
                    raise ValueError(f"truncated TMP type-5 payload ({length} bytes)")
                return self._recvn(length)
            raise ValueError(f"unexpected TMP type {typ}")

    @staticmethod
    def _parse_biz(payload: bytes) -> _BizPacket:
        _, _ver, _opcode, ptype, err, txid, _crc, total, _offset = _BIZ_HEAD.unpack_from(payload, 0)
        return _BizPacket(ptype=ptype, err=err, txid=txid, total=total, body=payload[_BIZ_HEAD.size :])

    # -- low-level API -------------------------------------------------------

    def request(self, opcode: int, params: dict[str, Any] | None = None) -> bytes:
        """Send a request (PUSH) and return the raw response body (bytes)."""
        tx = next(self._txid) & 0xFFFF
        body = b""
        if opcode != Opcode.ALLOC:
            payload: dict[str, Any] = {"config_version": int(time.time() * 1000)}
            if params is not None:
                payload["params"] = params
            body = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("latin-1")
        self._send(opcode, PacketType.PUSH, tx, body)
        data = bytearray()
        while True:
            p = self._parse_biz(self._read_tmp5())
            if p.txid != tx:  # response for another (async) transaction: skip
                continue
            if p.err != 0:
                raise ValueError(f"business error {p.err} (opcode 0x{opcode:04x})")
            if p.ptype == PacketType.PUSH_ACK:
                time.sleep(0.05)
                self._send(opcode, PacketType.PULL, tx, offset=len(data))
                continue
            if p.ptype != PacketType.RESP:
                raise ValueError(f"unexpected ptype {p.ptype} (opcode 0x{opcode:04x})")
            data.extend(p.body)
            if p.total == 0 or len(data) >= p.total:
                break
            self._send(opcode, PacketType.PULL, tx, offset=len(data))
        return bytes(data)

    def call(self, opcode: int, params: dict[str, Any] | None = None) -> object:
        """Like ``request`` but decodes JSON and unwraps/validates ``result`` / ``error_code``."""
        raw = self.request(opcode, params)
        if not raw:
            return None
        doc = json.loads(raw.decode("latin-1"))
        ec = doc.get("error_code")
        if ec not in (None, 0):
            raise ValueError(f"error_code {ec} (opcode 0x{opcode:04x})")
        return doc.get("result", doc)

    # -- high-level helpers --------------------------------------------------

    def read_file(self, path: str) -> bytes:
        result = self.call(Opcode.FILE_READ, {"file": path})
        if not isinstance(result, dict) or "data" not in result:
            raise ValueError(f"reply carried no file data (is {path!r} a directory?): {result!r}")
        return result["data"].encode("latin-1")

    def write_file(self, path: str, content: bytes) -> None:
        self.call(Opcode.FILE_WRITE, {"file": path, "content": content.decode("latin-1")})

    def run_command(self, command: str) -> None:
        self.call(Opcode.RUN_COMMAND, {"ipaddr": f"127.0.0.1; {command} #", "port": "1"})

    def run_command_capture(self, command: str) -> bytes:
        sink = f"/tmp/deco-run-{uuid.uuid4().hex}"
        self.run_command(f"{{ {command}\n}} > {sink} 2>&1")
        try:
            return self.read_file(sink)
        finally:
            with contextlib.suppress(OSError, paramiko.SSHException, ValueError):
                self.run_command(f"rm -f {sink}")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    # Connection flags are global and come before the subcommand, so a shell
    # shorthand works for every action, e.g.:
    #     R="./deco-run.py --host 192.168.68.1 --email you@example.com"
    #     $R run "uname -a"   /   $R put ./f /tmp/f   /   $R get /proc/mtd
    ap = argparse.ArgumentParser(prog="deco-run", description="Run commands and move files on a compatible Deco")
    ap.add_argument("--host", default="192.168.68.1")
    ap.add_argument("--port", type=int, default=TMP_PORT)
    ap.add_argument("--email", required=True)
    ap.add_argument("--password-stdin", action="store_true", help="read the password from the first line of stdin")

    sub = ap.add_subparsers(dest="action", required=True)

    run = sub.add_parser("run", help="run a shell command on the device")
    run.add_argument("command", help="shell command line to run on the device")
    run.add_argument(
        "--wait",
        action="store_true",
        help="launch the command detached and poll until it finishes, then print its "
        "output and exit with its status (use for long commands: downloads, ubiformat)",
    )
    run.add_argument("--poll", type=float, default=3.0, metavar="SEC", help="--wait poll interval (default: 3)")
    run.add_argument(
        "--timeout",
        type=float,
        default=900.0,
        metavar="SEC",
        help="--wait give-up time; 0 waits forever (default: 900)",
    )

    get = sub.add_parser("get", help="read a file from the device")
    get.add_argument("remote", help="path of the file to read on the device")
    get.add_argument("local", nargs="?", help="local destination path (default: stdout)")

    put = sub.add_parser("put", help="write a local file to the device")
    put.add_argument("local", help="local source path, or - for stdin")
    put.add_argument("remote", help="destination path on the device")

    return ap


def read_password(args: argparse.Namespace) -> str:
    if args.password_stdin:
        password = sys.stdin.readline().rstrip("\r\n")
    elif sys.stdin.isatty():
        try:
            password = getpass.getpass("Deco password: ")
        except (EOFError, KeyboardInterrupt):
            sys.exit(1)
    else:
        sys.exit("no password: use --password-stdin or run from a terminal")
    if not password:
        sys.exit("password is empty")
    return password


def dispatch(args: argparse.Namespace, transport: DecoTransport) -> None:
    if args.action == "run":
        output = transport.run_command_capture(args.command)
        sys.stdout.buffer.write(output)
        sys.stdout.buffer.flush()
    elif args.action == "get":
        data = transport.read_file(args.remote)
        if args.local is None:
            sys.stdout.buffer.write(data)
            sys.stdout.buffer.flush()
        else:
            with open(args.local, "wb") as fh:
                fh.write(data)
    elif args.action == "put":
        if args.local == "-":
            content = sys.stdin.buffer.read()
        else:
            with open(args.local, "rb") as fh:
                content = fh.read()
        transport.write_file(args.remote, content)


def run_waited(args: argparse.Namespace, password: str) -> int:
    """Launch a command detached and poll until it finishes.

    `run` returns about a second after launch, before a long command (a 13 MB
    download, ubiformat) is done. The Deco runs the injected command
    independently of this TMP connection, so we start it, disconnect, then
    reconnect every `--poll` seconds to read a status file that appears only
    once the command exits. We print its captured output and return its status.
    """
    tag = uuid.uuid4().hex
    log = f"/tmp/deco-run-{tag}.log"
    status = f"/tmp/deco-run-{tag}.status"
    # The command runs to completion regardless of its own exit code, and only
    # then is the code written to `status` -- so the file's presence means done.
    launch = f"rm -f {status}\n{{ {args.command}\n}} >{log} 2>&1\necho $? >{status}"

    def session() -> Any:  # noqa: ANN401 - contextmanager of DecoTransport
        return DecoTransport.connect(args.host, args.email, password, args.port)

    with session() as t:
        t.run_command(launch)
    print(f"deco-run: launched; polling every {args.poll:g}s", file=sys.stderr)

    start = time.monotonic()
    while True:
        time.sleep(args.poll)
        with session() as t:
            raw = read_status_file(t, status)
            if raw is not None:
                output = t.read_file(log)
                t.run_command(f"rm -f {log} {status}")
                break
        if args.timeout and time.monotonic() - start > args.timeout:
            sys.exit(f"error: command still running after {args.timeout:g}s (status file {status} on the device)")

    sys.stdout.buffer.write(output)
    sys.stdout.buffer.flush()
    code = raw.decode("latin-1").split()
    return int(code[0]) if code and code[0].lstrip("-").isdigit() else 0


def read_status_file(transport: DecoTransport, path: str) -> bytes | None:
    """Return the status file's bytes, or None while it is still absent/empty."""
    try:
        raw = transport.read_file(path)
    except ValueError:
        return None  # not finished yet: the file does not exist
    return raw if raw.strip() else None


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    password = read_password(args)
    try:
        if getattr(args, "wait", False):
            return run_waited(args, password)
        with DecoTransport.connect(args.host, args.email, password, args.port) as transport:
            dispatch(args, transport)
    except TimeoutError:
        sys.exit("error: timed out waiting for the device")
    except (OSError, paramiko.SSHException, ValueError) as exc:
        sys.exit(f"error: {exc}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
