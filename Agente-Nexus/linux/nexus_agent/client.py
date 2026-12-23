"""Cliente do canal local, sem acesso às credenciais do serviço."""
import json
import socket

SOCKET = '/run/nexus-agente/agent.sock'


def call(payload, timeout=5):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
        conn.settimeout(timeout)
        conn.connect(SOCKET)
        conn.sendall(json.dumps(payload).encode())
        conn.shutdown(socket.SHUT_WR)
        raw = bytearray()
        while chunk := conn.recv(4096):
            raw.extend(chunk)
            if len(raw) > 65536:
                raise RuntimeError('Resposta local excedeu o limite.')
        result = json.loads(raw)
        if not result.get('ok'):
            raise RuntimeError(result.get('erro', 'Operação recusada.'))
        return result['dados']
