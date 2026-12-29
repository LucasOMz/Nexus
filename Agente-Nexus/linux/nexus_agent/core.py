"""Coleta local e protocolo de comunicação do Nexus."""
import hashlib
import json
import os
from pathlib import Path
import platform
import socket
import subprocess
from datetime import datetime, timezone
from urllib import error, parse, request

from . import VERSION


def now():
    return datetime.now(timezone.utc).isoformat()


class AgentError(Exception):
    def __init__(self, message, status=None, detail=None):
        super().__init__(message)
        self.status = status
        # Código de erro devolvido pelo Nexus (ex.: "dispositivo_desconhecido").
        self.detail = detail


def command(args):
    try:
        result = subprocess.run(args, capture_output=True, text=True, timeout=20, check=True)
        return result.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def read(path):
    try:
        return Path(path).read_text().strip()
    except OSError:
        return ""


def collect():
    hostname = socket.gethostname()
    serial = read('/sys/class/dmi/id/product_serial')
    if serial.lower() in {'', 'none', 'unknown', 'default string', 'to be filled by o.e.m.', '0'}:
        machine = read('/etc/machine-id')
        if not machine:
            raise AgentError('Identificador da máquina indisponível.')
        serial = 'LINUX-' + hashlib.sha256(machine.encode()).hexdigest()[:24].upper()
    cpu = next((line.split(':', 1)[1].strip() for line in read('/proc/cpuinfo').splitlines()
                if line.startswith('model name')), platform.machine())
    mem = next((int(line.split()[1]) for line in read('/proc/meminfo').splitlines()
                if line.startswith('MemTotal:')), 0)
    osinfo = platform.freedesktop_os_release()
    rede = []
    try:
        interfaces = json.loads(command(['ip', '-j', 'address', 'show']) or '[]')
        for interface in interfaces:
            if interface.get('ifname') == 'lo':
                continue
            ips = [a['local'] for a in interface.get('addr_info', []) if a.get('family') == 'inet']
            rede.append({'nome': interface.get('ifname'), 'mac': interface.get('address'), 'ip': ', '.join(ips)})
    except (ValueError, KeyError):
        pass
    return {'serial': serial, 'hostname': hostname, 'coletado_em': now(),
            'basico': {'hostname': hostname, 'fabricante': read('/sys/class/dmi/id/sys_vendor') or None,
                       'modelo': read('/sys/class/dmi/id/product_name') or None,
                       'cpu': cpu, 'ram_gb': round(mem / 1048576, 2),
                       'so': osinfo.get('PRETTY_NAME', 'Linux')},
            'detalhes': {'agente': 'nexus-linux/' + VERSION, 'kernel': platform.release(),
                         'arquitetura': platform.machine(), 'rede': rede,
                         'usuarios_sessoes': command(['who']).splitlines()}}


def software():
    rows = command(['dpkg-query', '-W', '-f=${db:Status-Abbrev}\t${binary:Package}\t${Version}\n'])
    if rows:
        return [{'nome': parts[1], 'versao': parts[2], 'fabricante': 'Pacote Debian'}
                for row in rows.splitlines() if len(parts := row.split('\t')) == 3 and parts[0].startswith('ii')]
    rows = command(['rpm', '-qa', '--qf', '%{NAME}\t%{VERSION}-%{RELEASE}\t%{VENDOR}\n'])
    if rows:
        return [{'nome': p[0], 'versao': p[1], 'fabricante': p[2]}
                for row in rows.splitlines() if len(p := row.split('\t')) == 3]
    raise AgentError('Não foi possível consultar os pacotes instalados.')


def normalize_server(value):
    value = value.strip().rstrip('/')
    parsed = parse.urlsplit(value)
    if (parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username
            or parsed.password or parsed.query or parsed.fragment or parsed.path not in ('', '/api/v1')):
        raise AgentError('Use a URL do Nexus sem credenciais, parâmetros ou fragmentos.')
    return value.removesuffix('/api/v1')


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def api(server, route, payload=None, token=None):
    headers = {'Accept': 'application/json', 'User-Agent': 'NexusLinux/' + VERSION}
    if token:
        headers['Authorization'] = 'Bearer ' + token
    body = None
    if payload is not None:
        headers['Content-Type'] = 'application/json'
        body = json.dumps(payload).encode()
    req = request.Request(normalize_server(server) + route, data=body, headers=headers)
    try:
        with request.build_opener(NoRedirect).open(req, timeout=30) as response:
            raw = response.read(4 * 1024 * 1024 + 1)
            if len(raw) > 4 * 1024 * 1024:
                raise AgentError('Resposta do Nexus excedeu o tamanho permitido.')
            return json.loads(raw)
    except error.HTTPError as exc:
        detail = None
        try:
            detail = json.loads(exc.read(65536)).get('detail')
        except (OSError, ValueError, AttributeError):
            pass
        if not isinstance(detail, str):
            detail = None
        raise AgentError(f'Nexus retornou HTTP {exc.code}. Confira o vínculo e a configuração.', exc.code, detail) from None
    except (OSError, ValueError, error.URLError):
        raise AgentError('Falha de comunicação. Confira rede, URL e certificado do servidor.') from None


def atomic_json(path, data, mode=0o600):
    path = Path(path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary = path.with_suffix('.tmp')
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, mode)
    with os.fdopen(fd, 'w') as stream:
        json.dump(data, stream, ensure_ascii=False)
        stream.flush()
        os.fsync(stream.fileno())
    os.chmod(temporary, mode)
    os.replace(temporary, path)
