"""Record the Windows token and kernel socket decisions in the actual CLI execution context."""
import ctypes as C
from ctypes import wintypes as W
import json
import socket
import struct

def token():
    api = C.windll.advapi32
    handle = W.HANDLE()
    if not api.OpenProcessToken(W.HANDLE(-1), 8, C.byref(handle)):
        raise C.WinError()
    def info(kind):
        size = W.DWORD()
        api.GetTokenInformation(handle, kind, None, 0, C.byref(size))
        buf = C.create_string_buffer(size.value)
        if not api.GetTokenInformation(handle, kind, buf, size, C.byref(size)):
            raise C.WinError()
        return buf
    def sid(address):
        output = W.LPWSTR()
        if not api.ConvertSidToStringSidW(C.c_void_p(address), C.byref(output)):
            raise C.WinError()
        try:
            return output.value
        finally:
            C.windll.kernel32.LocalFree(C.cast(output, C.c_void_p))
    class Entry(C.Structure):
        _fields_ = [("sid", C.c_void_p), ("attrs", W.DWORD)]
    try:
        is_container = bool(W.DWORD.from_buffer(info(29)).value)
        caps = info(30)
        count = W.DWORD.from_buffer(caps).value
        offset = C.alignment(Entry)
        container = info(31)
        return dict(appcontainer=is_container,
                    sid=sid(C.c_void_p.from_buffer(container).value) if is_container else None,
                    capabilities=[sid(Entry.from_buffer(caps, offset+i*C.sizeof(Entry)).sid) for i in range(count)])
    finally:
        C.windll.kernel32.CloseHandle(handle)


def probes():
    result = {}
    for address in ("127.0.0.1", "::1", "1.1.1.1", "2606:4700:4700::1111"):
        family = socket.AF_INET6 if ":" in address else socket.AF_INET
        for mode in (socket.SOCK_STREAM, socket.SOCK_DGRAM):
            key = f"{address}/{mode.name}"
            with socket.socket(family, mode) as sock:
                sock.settimeout(2)
                try:
                    sock.connect((address, 443))
                    if mode == socket.SOCK_DGRAM:
                        sock.send(b"")
                    result[key] = "send accepted; delivery unconfirmed" if mode == socket.SOCK_DGRAM else "connected"
                except OSError as exc:
                    result[key] = dict(errno=exc.errno, winerror=exc.winerror)
    return result


def public_dns():
    # Public example domain only. UDP send success alone is not evidence of delivery.
    query = struct.pack("!6H", 0x5135, 0x0100, 1, 0, 0, 0) + b"\x07example\x03com\x00\x00\x01\x00\x01"
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(2)
        try:
            sock.connect(("1.1.1.1",53))
            sock.send(query)
            reply = sock.recv(512)
            return "response" if reply[:2] == query[:2] and len(reply)>=12 else "unexpected"
        except OSError as exc:
            return dict(error=type(exc).__name__, winerror=exc.winerror)


if __name__ == "__main__":
    record = dict(token=token(), sockets=probes(), public_dns=public_dns())
    print(json.dumps(record, indent=2), flush=True)
