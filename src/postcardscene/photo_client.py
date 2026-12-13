"""One bounded read-only request to the runtime's private photo listener."""

import json
import socket

SOCKET_PATH = "/run/postcardscene/photos.sock"
REQUEST_LIMIT = 32 * 1024
REPLY_LIMIT = 128 * 1024


def photos(action, path, recursive=False, candidates=None):
    request = dict(action=action, path=path, recursive=recursive, candidates=candidates)
    packet = json.dumps(request, ensure_ascii=False).encode()
    if len(packet) > REQUEST_LIMIT:
        return {"error": "limit"}
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as client:
            client.settimeout(5)
            client.connect(SOCKET_PATH)
            client.sendall(packet)
            data = client.recv(REPLY_LIMIT + 1)
            if len(data) <= REPLY_LIMIT:
                return json.loads(data)
    except TimeoutError:
        return {"error": "timeout"}
    except (OSError, ValueError, RecursionError):
        pass
    return {"error": "runtime"}
