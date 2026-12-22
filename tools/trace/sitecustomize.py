"""Loaded into the hub by tools/trace_egress.py (through PYTHONPATH): writes
down every outgoing connection attempt and every name lookup the hub makes,
before it happens."""
import json
import os
import socket
import threading

_LOG = os.environ.get("STARGATE_TRACE_LOG")
_lock = threading.Lock()


def _note(kind, target):
    if not _LOG:
        return
    with _lock, open(_LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps({"kind": kind, "target": [str(t) for t in target] if isinstance(target, tuple) else str(target)}) + "\n")


_connect = socket.socket.connect
_connect_ex = socket.socket.connect_ex
_sendto = socket.socket.sendto
_getaddrinfo = socket.getaddrinfo


def connect(self, address):
    _note("connect/" + ("udp" if self.type == socket.SOCK_DGRAM else "tcp"), address)
    return _connect(self, address)


def connect_ex(self, address):
    _note("connect/" + ("udp" if self.type == socket.SOCK_DGRAM else "tcp"), address)
    return _connect_ex(self, address)


def sendto(self, data, *args):
    _note("sendto", args[-1])
    return _sendto(self, data, *args)


def getaddrinfo(host, *a, **k):
    _note("lookup", host)
    res = _getaddrinfo(host, *a, **k)
    if _LOG and host:
        with _lock, open(_LOG, "a", encoding="utf-8") as f:  # which addresses the name gave (cloud mode)
            f.write(json.dumps({"kind": "answer", "target": str(host),
                                "ips": sorted({str(r[4][0]) for r in res})}) + "\n")
    return res


socket.socket.connect = connect
socket.socket.connect_ex = connect_ex
socket.socket.sendto = sendto
socket.getaddrinfo = getaddrinfo
