"""Serviço systemd e canal local com autenticação pelo UID do processo cliente."""
import json
from concurrent.futures import ThreadPoolExecutor
import logging
import os
from pathlib import Path
import random
import signal
import socket
import struct
import threading
import time

from .core import AgentError, api, atomic_json, collect, normalize_server, now, software
from . import VERSION

ROOT = Path('/var/lib/nexus-agente')
SOCKET = '/run/nexus-agente/agent.sock'
log = logging.getLogger('nexus-agente')


class Agent:
    def __init__(self, root=ROOT):
        self.root = Path(root)
        self.lock = threading.RLock()
        self.operation_lock = threading.Lock()
        self.wake = threading.Event()
        self.stop = threading.Event()
        self.config = self.load('config.json', {})
        self.status = self.load('status.json', {})
        self.status.update(servico='Em execução', versao=VERSION, hostname=socket.gethostname(), ocupado=False)
        self.last_manual = float('-inf')
        # Relógio próprio do software: o inventário segue o intervalo em
        # minutos definido no Nexus; o software, o intervalo em horas.
        self.software_due = 0.0
        self.software_interval = 3600
        self.pending = self.load('resultado.json', None)
        self.generation = 0

    def load(self, name, fallback):
        try:
            return json.loads((self.root / name).read_text())
        except FileNotFoundError:
            return fallback

    def public(self):
        with self.lock:
            return {**self.status, 'configurado': bool(self.config.get('token')),
                    'servidor': self.config.get('servidor', ''), 'ativo_id': self.config.get('ativo_id')}

    def publish(self, **fields):
        with self.lock:
            self.status.update(fields)
            atomic_json(self.root / 'status.json', self.status)

    def handle(self, data, uid):
        operation = data.get('operacao')
        if operation == 'status':
            return self.public()
        if operation == 'sincronizar':
            with self.lock:
                if not self.config.get('token'):
                    raise AgentError('Configure a conexão primeiro.')
                if time.monotonic() - self.last_manual < 30:
                    raise AgentError('Aguarde 30 segundos entre solicitações manuais.')
                self.last_manual = time.monotonic()
                self.wake.set()
            return {'mensagem': 'Sincronização solicitada. O serviço atualizará o resultado nesta janela.'}
        if operation != 'configurar' or uid != 0:
            raise AgentError('Esta operação exige autorização administrativa.')
        server = normalize_server(str(data.get('servidor', '')))
        code = str(data.get('codigo', '')).strip()
        if not 4 <= len(code) <= 64:
            raise AgentError('Informe um código de instalação válido.')
        # Configuração e coleta são serializadas para preservar o vínculo na troca de servidor.
        with self.operation_lock:
            payload = collect()
            result = api(server, '/api/v1/agente/registrar', {**payload, 'codigo': code})
            if not result.get('ok') or not result.get('token') or not result.get('ativo_id'):
                raise AgentError('O Nexus ainda não confirmou o vínculo do equipamento.')
            config = {'servidor': server, 'token': result['token'], 'ativo_id': result['ativo_id']}
            atomic_json(self.root / 'config.json', config)
            self.config = config
            self.generation += 1
            self.publish(sucesso_em=None, tentativa_em=None, software_em=None, pacotes=0,
                         erro='', aviso='', etapa='Primeira coleta solicitada')
            self.pending = None
            atomic_json(self.root / 'resultado.json', None)
            self.wake.set()
        return {'mensagem': 'Conexão configurada. Primeira coleta solicitada automaticamente.'}

    def send_collection(self, config, force_software=True):
        self.publish(ocupado=True, etapa='Coletando hardware', tentativa_em=now(), erro='')
        started = time.monotonic()
        data = collect()
        self.publish(etapa='Enviando inventário')
        result = api(config['servidor'], '/api/v1/agente/inventario', data, config['token'])
        if not result.get('ok'):
            raise AgentError('O Nexus não confirmou o inventário.')
        self.publish(sucesso_em=now(), duracao_segundos=round(time.monotonic() - started, 2))
        self.software_interval = max(1, min(168, int(result.get('intervalo_software_horas', 1)))) * 3600
        if force_software or time.monotonic() >= self.software_due:
            self.send_software(config)
        return max(15, min(1440, int(result.get('intervalo_inventario_minutos', 60)))) * 60

    def send_software(self, config):
        self.publish(etapa='Coletando pacotes instalados')
        try:
            packages = software()
            result_sw = api(config['servidor'], '/api/v1/agente/software', {'software': packages}, config['token'])
            if not result_sw.get('ok'):
                raise AgentError('O Nexus não confirmou o inventário de software.')
            self.software_due = time.monotonic() + self.software_interval
            self.publish(software_em=now(), pacotes=len(packages), aviso='')
        except AgentError as exc:
            # Nova tentativa só no próximo intervalo: um Nexus fora do ar não
            # deve receber uma lista de pacotes a cada consulta de 30 s.
            self.software_due = time.monotonic() + self.software_interval
            self.publish(aviso=str(exc))

    def remote(self, config):
        if self.pending:
            try:
                api(config['servidor'], '/api/v1/agente/acoes/resultado', self.pending, config['token'])
            except AgentError as exc:
                if exc.status not in (404, 409):
                    raise
                log.warning('Solicitação remota encerrada ou expirada no Nexus')
            self.pending = None
            atomic_json(self.root / 'resultado.json', None)
        action = api(config['servidor'], '/api/v1/agente/acoes/consultar', {}, config['token']).get('acao')
        if not action:
            return
        kind = action.get('tipo')
        if kind == 'coletar':
            try:
                self.send_collection(config)
                outcome = 'coleta_enviada'
            except AgentError:
                outcome = 'falha_coleta'
        elif kind == 'testar_comunicacao':
            outcome = 'comunicacao_ok'
        elif kind == 'status_servico':
            outcome = 'servico_em_execucao'
        else:
            log.warning('Ação não reconhecida recusada')
            return
        self.pending = {'id': int(action['id']), 'resultado': outcome}
        atomic_json(self.root / 'resultado.json', self.pending)
        api(config['servidor'], '/api/v1/agente/acoes/resultado', self.pending, config['token'])
        self.pending = None
        atomic_json(self.root / 'resultado.json', None)

    def run(self):
        next_collection = next_poll = 0.0
        failures = 0
        generation = -1
        while not self.stop.is_set():
            manual = self.wake.wait(1)
            self.wake.clear()
            with self.operation_lock:
                config = dict(self.config)
                if generation != self.generation:
                    generation = self.generation
                    next_collection = next_poll = 0
                    failures = 0
                if not config.get('token'):
                    continue
                moment = time.monotonic()
                worked = False
                try:
                    if manual or moment >= next_collection:
                        worked = True
                        interval = self.send_collection(config, force_software=manual)
                        next_collection = time.monotonic() + interval + random.uniform(0, 30)
                        failures = 0
                        self.publish(proxima_em_segundos=interval)
                    if moment >= next_poll:
                        worked = True
                        next_poll = time.monotonic() + 30 + random.uniform(0, 10)
                        self.remote(config)
                        # Software com intervalo menor que o do inventário.
                        if self.software_due and time.monotonic() >= self.software_due:
                            self.send_software(config)
                    if worked:
                        self.publish(ocupado=False, etapa='Aguardando próximo ciclo', erro='')
                except Exception as exc:
                    failures += 1
                    retry = min(900, 30 * 2 ** min(failures - 1, 5))
                    next_collection = max(next_collection, time.monotonic() + retry)
                    next_poll = time.monotonic() + retry
                    message = str(exc) if isinstance(exc, AgentError) else 'Falha interna. Consulte o log do serviço.'
                    self.publish(ocupado=False, etapa='Nova tentativa agendada', erro=message)
                    log.warning('Falha no ciclo (%s)', type(exc).__name__)


def serve(agent):
    slots = threading.BoundedSemaphore(4)

    def respond(conn):
        try:
            with conn:
                conn.settimeout(3)
                uid = struct.unpack('3i', conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))[1]
                try:
                    raw = bytearray()
                    while chunk := conn.recv(4096):
                        raw.extend(chunk)
                        if len(raw) > 8192:
                            raise AgentError('Solicitação muito grande.')
                    result = {'ok': True, 'dados': agent.handle(json.loads(raw), uid)}
                except Exception as exc:
                    result = {'ok': False, 'erro': str(exc) if isinstance(exc, AgentError) else 'Solicitação inválida.'}
                try:
                    conn.sendall(json.dumps(result).encode())
                except OSError:
                    pass
        finally:
            slots.release()

    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
        listener.bind(SOCKET)
        os.chmod(SOCKET, 0o666)
        listener.listen(8)
        listener.settimeout(1)
        with ThreadPoolExecutor(max_workers=4) as pool:
            while not agent.stop.is_set():
                try:
                    conn, _ = listener.accept()
                except TimeoutError:
                    continue
                if slots.acquire(blocking=False):
                    pool.submit(respond, conn)
                else:
                    conn.close()


def main():
    logging.basicConfig(level=logging.INFO, format='%(levelname)s %(message)s')
    agent = Agent()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: agent.stop.set())
    Path(SOCKET).unlink(missing_ok=True)
    threading.Thread(target=serve, args=(agent,), daemon=True).start()
    log.info('Agente Linux 1.0.0 iniciado')
    agent.run()


if __name__ == '__main__':
    main()
