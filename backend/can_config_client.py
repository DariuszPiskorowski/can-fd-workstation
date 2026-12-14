"""Client for the optional, constrained host SocketCAN configuration service."""
import json
import socket

SOCKET_PATH = '/run/can-fd-workstation/control.sock'


def request(payload):
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
            conn.settimeout(120)
            conn.connect(SOCKET_PATH)
            conn.sendall(json.dumps(payload).encode() + b'\n')
            with conn.makefile('rb') as stream:
                line = stream.readline(32769)
        if not line.endswith(b'\n') or len(line) > 32768:
            return {'ok': False, 'error': 'Invalid response from CAN configuration service'}
        data = json.loads(line)
        if not isinstance(data, dict):
            return {'ok': False, 'error': 'Invalid response from CAN configuration service'}
        return data
    except (OSError, ValueError) as exc:
        return {'ok': False, 'error': f'CAN configuration service unavailable: {exc}'}
