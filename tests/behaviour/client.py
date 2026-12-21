"""Runs an Eel app in its own process and talks to it like a browser would, without needing a browser."""
from __future__ import annotations

import base64
import contextlib
import json
import os
import socket
import struct
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[2]


class Refused(Exception):
    """The server did not accept the websocket."""


class Page:
    """A minimal websocket client in the role of eel.js."""

    def __init__(self, port: int, page: str = 'index.html', origin: Optional[str] = '', host: Optional[str] = None) -> None:
        host = host or f'localhost:{port}'
        if origin == '':
            origin = f'http://{host}'
        self.sock = socket.create_connection(('127.0.0.1', port), timeout=10)
        lines = [f'GET /eel?page={page} HTTP/1.1', f'Host: {host}', 'Upgrade: websocket', 'Connection: Upgrade',
                 f'Sec-WebSocket-Key: {base64.b64encode(os.urandom(16)).decode()}', 'Sec-WebSocket-Version: 13']
        if origin:
            lines.append(f'Origin: {origin}')
        self.sock.sendall('\r\n'.join(lines + ['', '']).encode())
        self.buffer = b''
        while b'\r\n\r\n' not in self.buffer:
            data = self.sock.recv(4096)
            if not data:
                raise Refused('connection closed')
            self.buffer += data
        head, self.buffer = self.buffer.split(b'\r\n\r\n', 1)
        if b' 101 ' not in head.split(b'\r\n')[0]:
            raise Refused(head.split(b'\r\n')[0].decode())

    def _read(self, n: int) -> bytes:
        while len(self.buffer) < n:
            data = self.sock.recv(65536)
            if not data:
                raise Refused('connection closed')
            self.buffer += data
        out, self.buffer = self.buffer[:n], self.buffer[n:]
        return out

    def receive(self) -> Dict[str, Any]:
        first, second = self._read(2)
        if first == 0x88:
            raise Refused(self._read(second)[2:].decode())
        assert first == 0x81 and not second & 0x80, f'invalid frame header {first:#x} {second:#x}'
        size = second
        if size == 126:
            size = struct.unpack('>H', self._read(2))[0]
        elif size == 127:
            size = struct.unpack('>Q', self._read(8))[0]
        return json.loads(self._read(size))  # type: ignore[no-any-return]

    def send(self, message: Dict[str, Any]) -> None:
        data = json.dumps(message).encode()
        mask = os.urandom(4)
        size = bytes([0x80 | len(data)]) if len(data) < 126 else bytes([0x80 | 126]) + struct.pack('>H', len(data))
        self.sock.sendall(b'\x81' + size + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))

    def call(self, name: str, *args: Any) -> Dict[str, Any]:
        """Calls a Python function and waits for its answer."""
        self.send({'call': 1.5, 'name': name, 'args': args})
        while True:
            m = self.receive()
            if m.get('return') == 1.5:
                return m

    def drop(self) -> None:
        """Breaks the connection without saying goodbye, like a crash or a sleeping computer."""
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack('hh' if os.name == 'nt' else 'ii', 1, 0))
        self.sock.close()

    def close(self) -> None:
        self.sock.sendall(b'\x88\x80' + os.urandom(4))
        self.sock.close()


def free_port() -> int:
    with socket.socket() as s:
        s.bind(('localhost', 0))
        return int(s.getsockname()[1])


def get(port: int, path: str, headers: Optional[Dict[str, str]] = None) -> Tuple[int, Dict[str, str], str]:
    import http.client
    c = http.client.HTTPConnection('127.0.0.1', port, timeout=10)
    c.request('GET', path, headers=headers or {})
    r = c.getresponse()
    return r.status, {k.lower(): v for k, v in r.getheaders()}, r.read().decode('utf-8', 'replace')


@contextlib.contextmanager
def app(tmp_path: Path, code: str, web: Optional[Dict[str, str]] = None, start: str = '',
        after: str = '') -> Iterator[Tuple[int, 'subprocess.Popen[str]']]:
    """Starts an app with the given Python code; `start` holds extra arguments for eel.start()."""
    folder = tmp_path / 'web'
    folder.mkdir(exist_ok=True)
    for name, text in {'index.html': '<script src="/eel.js"></script>', **(web or {})}.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(text, 'utf-8')
    port = free_port()
    script = tmp_path / 'main.py'
    script.write_text(f'import eel\neel.init({str(folder)!r})\n{code}\neel.start("index.html", mode=None, port={port}, {start})\n{after}\n', 'utf-8')
    env = {**os.environ, 'PYTHONPATH': os.environ.get('EEL_UNDER_TEST', str(ROOT)), 'PYTHONUNBUFFERED': '1', 'PYTHONIOENCODING': 'utf-8'}
    proc = subprocess.Popen([sys.executable, str(script)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding='utf-8', env=env)
    try:
        for _ in range(200):
            if proc.poll() is not None:
                raise RuntimeError(f'the app ended early:\n{proc.stdout.read() if proc.stdout else ""}')
            with contextlib.suppress(OSError), socket.create_connection(('127.0.0.1', port), timeout=0.2):
                break
            time.sleep(0.05)
        yield port, proc
    finally:
        proc.kill()
        proc.wait()


def output(proc: 'subprocess.Popen[str]') -> str:
    """Stops the app and returns what it printed."""
    proc.kill()
    return proc.stdout.read() if proc.stdout else ''


__all__: List[str] = ['Page', 'Refused', 'app', 'free_port', 'get', 'output']
