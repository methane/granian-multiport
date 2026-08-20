from __future__ import annotations

import os
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

PROJECT_ROOT = Path(__file__).parents[1]


def _free_consecutive_ports(count: int) -> tuple[int, ...]:
    # Binding port 0 cannot reserve a consecutive range, so probe candidate
    # ranges and close them immediately before starting the subprocess.
    for base in range(20000, 60000 - count):
        sockets = []
        try:
            for port in range(base, base + count):
                sock = socket.socket()
                sock.bind(("127.0.0.1", port))
                sockets.append(sock)
        except OSError:
            continue
        finally:
            for sock in sockets:
                sock.close()
        if len(sockets) == count:
            return tuple(range(base, base + count))
    raise RuntimeError("unable to find consecutive test ports")


def _get_pid(port: int) -> int:
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=0.5) as response:
        return int(response.read())


def test_each_port_is_owned_by_one_worker():
    ports = _free_consecutive_ports(3)
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "granian_multiport",
            "--ports",
            ",".join(map(str, ports)),
            "tests.app:app",
            "--interface",
            "asginl",
            "--no-log",
        ],
        cwd=PROJECT_ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        encoding="utf-8",
        start_new_session=True,
    )

    try:
        deadline = time.monotonic() + 15
        pids = None
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise AssertionError(process.stdout.read())
            try:
                pids = tuple(_get_pid(port) for port in ports)
                break
            except (OSError, ValueError):
                time.sleep(0.05)

        assert pids is not None, process.stdout.read()
        assert len(set(pids)) == len(ports)
        assert tuple(_get_pid(port) for port in ports) == pids
    finally:
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGTERM)
        process.wait(timeout=10)
