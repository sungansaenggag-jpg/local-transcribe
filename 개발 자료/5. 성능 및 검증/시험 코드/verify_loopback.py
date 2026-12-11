"""Use a temporary loopback-only peer to distinguish UDP send success from delivery."""
import argparse
import json
import selectors
import socket
import time

from runtime import APP

OUT = APP / "checks/endurance"
PAYLOAD = b"stage-five-local-control"

def client(ports):
    record = {}
    for label, port in ports.items():
        family = socket.AF_INET6 if "v6" in label else socket.AF_INET
        mode = socket.SOCK_STREAM if "tcp" in label else socket.SOCK_DGRAM
        address = ("::1" if family == socket.AF_INET6 else "127.0.0.1", port)
        with socket.socket(family, mode) as sock:
            sock.settimeout(1)
            try:
                sock.connect(address)
                sock.sendall(PAYLOAD)
                record[label] = "echoed" if sock.recv(128) == PAYLOAD else "wrong"
            except OSError as exc:
                record[label] = str(exc)
    return record

def serve():
    from contextlib import ExitStack
    with ExitStack() as stack:
        selector = stack.enter_context(selectors.DefaultSelector())
        ports = {}
        for family, ip, version in ((socket.AF_INET, "127.0.0.1", "v4"), (socket.AF_INET6, "::1", "v6")):
            for mode, proto in ((socket.SOCK_STREAM, "tcp"), (socket.SOCK_DGRAM, "udp")):
                sock = stack.enter_context(socket.socket(family, mode))
                sock.bind((ip, 0))
                if mode == socket.SOCK_STREAM:
                    sock.listen(2)
                selector.register(sock, selectors.EVENT_READ, proto)
                ports[version+proto] = sock.getsockname()[1]
        (OUT/"echo-ports.json").write_text(json.dumps(ports))
        finish = time.monotonic()+240
        stop = OUT/"echo-finished"
        previous = stop.stat().st_mtime_ns if stop.exists() else None
        while time.monotonic() < finish:
            if stop.exists() and stop.stat().st_mtime_ns != previous:
                break
            for key, _ in selector.select(.25):
                if key.data == "tcp":
                    with key.fileobj.accept()[0] as conn:
                        conn.settimeout(1)
                        if conn.recv(128) == PAYLOAD:
                            conn.sendall(PAYLOAD)
                else:
                    data, addr = key.fileobj.recvfrom(128)
                    if data == PAYLOAD:
                        key.fileobj.sendto(PAYLOAD, addr)

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["serve", "control", "restricted"])
    mode = parser.parse_args().mode
    if mode == "serve":
        serve()
    else:
        record = client(json.loads((OUT/"echo-ports.json").read_bytes()))
        print(record)
        (OUT/f"echo-{mode}.json").write_text(json.dumps(record, ensure_ascii=False), "utf-8")
        assert all((v == "echoed") == (mode == "control") for v in record.values())
