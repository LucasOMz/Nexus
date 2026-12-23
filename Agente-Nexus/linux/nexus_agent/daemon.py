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
from . import identity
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
        # Sessão curta do agente 1.2 (só em memória).
        self.session = None
        self.session_until = 0.0
        self.next_check = 0.0
        self.next_clone_check = 0.0

    def load(self, name, fallback):
        try:
            return json.loads((self.root / name).read_text())
        except FileNotFoundError:
            return fallback

    def public(self):
        with self.lock:
            c = self.config
            return {**self.status, 'configurado': bool(c.get('servidor') and (c.get('dispositivo_id') or c.get('token'))),
                    'servidor': c.get('servidor', ''), 'ativo_id': c.get('ativo_id'),
                    'estado': c.get('estado') if c.get('dispositivo_id') else None,
                    'mensagem': c.get('mensagem'), 'conferencia': c.get('conferencia'),
                    'protecao': 'arquivo protegido (root, 0600)' if c.get('dispositivo_id') else None}

    # ------------------------------------------------------------ identidade
    def save_config(self):
        atomic_json(self.root / 'config.json', self.config)

    def forget_identity(self, delete_key=True):
        if delete_key:
            identity.delete_key(self.root)
        for field in ('dispositivo_id', 'estado', 'mensagem', 'conferencia', 'ativo_id'):
            self.config.pop(field, None)
        self.session = None

    def apply(self, answer):
        """Grava a situação devolvida pelo Nexus. True = acabou de ser aprovada."""
        before = self.config.get('estado')
        if answer.get('dispositivo_id'):
            self.config['dispositivo_id'] = int(answer['dispositivo_id'])
        if answer.get('estado'):
            self.config['estado'] = answer['estado']
        self.config['mensagem'] = answer.get('mensagem')
        if answer.get('codigo_conferencia'):
            self.config['conferencia'] = answer['codigo_conferencia']
        approved = self.config.get('estado') == 'aprovado'
        if approved and answer.get('ativo_id'):
            self.config['ativo_id'] = int(answer['ativo_id'])
            # O token fixo do 1.0 foi migrado e não vale mais.
            self.config.pop('token', None)
            self.config.pop('codigo', None)
        if not approved:
            self.session = None
        self.save_config()
        return approved and before != 'aprovado'

    def enroll(self):
        key = identity.load_key(self.root)
        if key is None:
            key = identity.create_key(self.root)
            self.config['impressao'] = identity.fingerprint()
            self.save_config()
        data = collect()
        public = identity.public_text(key)
        body = {**data, 'chave': public, 'protecao': 'arquivo', 'sistema': 'linux', 'versao': VERSION,
                'assinatura': identity.sign(key, f"nexus.inscricao.v1\n{public}\n{data['hostname']}\n{data['serial']}"),
                'uuid': self.config['impressao'].get('uuid'), 'sid': self.config['impressao'].get('machine_id'),
                'no_dominio': False, 'dominio': None, 'codigo': self.config.get('codigo')}
        # Token do 1.0, se existe: prova que a máquina já era vinculada (migração).
        return self.apply(api(self.config['servidor'], '/api/v1/agente/dispositivos', body, self.config.get('token')))

    def check(self):
        try:
            answer = api(self.config['servidor'], '/api/v1/agente/dispositivos/desafio',
                         {'dispositivo_id': self.config['dispositivo_id']})
        except AgentError as exc:
            if exc.detail == 'dispositivo_desconhecido':
                log.warning('O Nexus não conhece mais esta identidade: nova inscrição')
                self.forget_identity()
                self.save_config()
            raise
        fresh = self.apply(answer)
        if self.config.get('estado') == 'aprovado' and answer.get('desafio'):
            self.open_session(answer['desafio'])
        return fresh

    def open_session(self, challenge):
        key = identity.load_key(self.root)
        if key is None:
            raise AgentError('A chave do dispositivo não foi encontrada.')
        device = self.config['dispositivo_id']
        answer = api(self.config['servidor'], '/api/v1/agente/dispositivos/sessao',
                     {'dispositivo_id': device, 'desafio': challenge,
                      'assinatura': identity.sign(key, f'nexus.sessao.v1\n{device}\n{challenge}')})
        if not answer.get('token'):
            raise AgentError('O Nexus não abriu a sessão.')
        self.session = answer['token']
        self.session_until = time.monotonic() + max(60, int(answer.get('validade_segundos') or 3600) - 300)

    def ensure(self):
        """Inscrição, conferência de clone e fila. Devolve (aprovada, recém-aprovada)."""
        fresh = False
        c = self.config
        if not c.get('servidor'):
            return False, False
        current = None
        if time.monotonic() >= self.next_clone_check:
            self.next_clone_check = time.monotonic() + 600
            current = identity.fingerprint()
        if current and (c.get('dispositivo_id') or identity.load_key(self.root)) \
                and identity.differs(c.get('impressao'), current):
            log.warning('Configuração herdada de outra máquina (imagem): criando identidade nova')
            # A chave da imagem não é apagada antes: ela é sobrescrita pela nova.
            self.forget_identity()
            c.pop('token', None)
            c['impressao'] = current
            self.save_config()
        if c.get('legado'):
            return bool(c.get('token') and c.get('ativo_id')), False
        try:
            if not c.get('dispositivo_id'):
                fresh = self.enroll()
            elif c.get('estado') != 'aprovado' or not c.get('ativo_id'):
                if time.monotonic() < self.next_check:
                    return False, False
                self.next_check = time.monotonic() + random.uniform(60, 120)
                fresh = self.check()
        except AgentError as exc:
            if exc.status in (404, 405) and not c.get('dispositivo_id'):
                # Nexus anterior ao 1.2: continua com o token fixo.
                c['legado'] = True
                self.save_config()
                return bool(c.get('token') and c.get('ativo_id')), False
            raise
        return c.get('estado') == 'aprovado' and bool(c.get('ativo_id')), fresh

    def credential(self):
        if not self.config.get('dispositivo_id'):
            return self.config.get('token')
        if self.session and time.monotonic() < self.session_until:
            return self.session
        self.session = None
        self.check()
        return self.session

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
                if not self.config.get('servidor'):
                    raise AgentError('Configure a conexão primeiro.')
                self.next_check = 0
                if time.monotonic() - self.last_manual < 30:
                    raise AgentError('Aguarde 30 segundos entre solicitações manuais.')
                self.last_manual = time.monotonic()
                self.wake.set()
            return {'mensagem': 'Sincronização solicitada. O serviço atualizará o resultado nesta janela.'}
        if operation != 'configurar' or uid != 0:
            raise AgentError('Esta operação exige autorização administrativa.')
        server = normalize_server(str(data.get('servidor', '')))
        # Código de instalação opcional (1.2): sem ele, a máquina vai para a
        # fila de aprovação do Nexus.
        code = str(data.get('codigo', '') or '').strip()
        if code and not 4 <= len(code) <= 64:
            raise AgentError('Código de instalação inválido. Deixe em branco para enviar à fila de aprovação.')
        # Configuração e coleta são serializadas para preservar o vínculo na troca de servidor.
        with self.operation_lock:
            previous = dict(self.config)
            same = previous.get('servidor') == server
            if not same or previous.get('estado') in ('recusado', 'revogado'):
                # Outro servidor, ou recusada/revogada: chave nova, volta à fila.
                self.forget_identity()
            if not same:
                self.config = {'servidor': server, 'impressao': identity.fingerprint()}
            self.config.pop('legado', None)
            if code:
                self.config['codigo'] = code
            self.save_config()
            try:
                approved, _ = self.ensure()
            except AgentError as exc:
                if exc.detail == 'codigo_obrigatorio':
                    raise AgentError('O Nexus exige um código de instalação. Gere um em Administração › Agente Nexus.')
                if exc.status and exc.status < 500 and exc.status != 429:
                    raise
                approved = False
            if self.config.get('legado') and code and not approved:
                approved = self.register_legacy(server, code)
            self.generation += 1
            self.publish(sucesso_em=None, tentativa_em=None, software_em=None, pacotes=0,
                         erro='', aviso='', etapa='Primeira coleta solicitada' if approved else 'Aguardando aprovação')
            self.pending = None
            atomic_json(self.root / 'resultado.json', None)
            self.wake.set()
        if approved:
            return {'mensagem': 'Máquina aprovada no Nexus. Primeira coleta solicitada automaticamente.'}
        if self.config.get('estado') == 'pendente':
            return {'mensagem': 'Máquina enviada para aprovação no Nexus. Código de conferência: '
                                f"{self.config.get('conferencia')}. Assim que a TI aprovar, a coleta começa sozinha."}
        return {'mensagem': self.config.get('mensagem') or 'O Nexus não respondeu agora. O agente tenta de novo sozinho.'}

    def register_legacy(self, server, code):
        """Registro do 1.0 (token fixo), só para um Nexus sem as rotas do 1.2."""
        result = api(server, '/api/v1/agente/registrar', {**collect(), 'codigo': code})
        if not result.get('ok') or not result.get('token') or not result.get('ativo_id'):
            raise AgentError('O Nexus ainda não confirmou o vínculo do equipamento.')
        self.config.update(token=result['token'], ativo_id=result['ativo_id'])
        self.config.pop('codigo', None)
        self.save_config()
        return True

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
                if generation != self.generation:
                    generation = self.generation
                    next_collection = next_poll = 0
                    failures = 0
                if not self.config.get('servidor'):
                    continue
                moment = time.monotonic()
                worked = False
                try:
                    if manual:
                        self.next_check = 0
                    elif self.config.get('estado') == 'aprovado' and moment < min(next_collection, next_poll):
                        continue  # nada vencido neste segundo
                    approved, fresh = self.ensure()
                    if not approved:
                        if self.config.get('dispositivo_id') and self.status.get('etapa') != 'Aguardando aprovação no Nexus':
                            self.publish(etapa='Aguardando aprovação no Nexus', erro='', ocupado=False)
                        continue
                    if fresh:
                        log.info('Máquina aprovada no Nexus: iniciando a coleta')
                        manual = True
                    token = self.credential()
                    if not token:
                        continue
                    config = {**self.config, 'token': token}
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
                    if isinstance(exc, AgentError) and exc.status == 401:
                        self.session = None  # sessão vencida ou cortada: pede outra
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
    log.info('Agente Linux %s iniciado', VERSION)
    agent.run()


if __name__ == '__main__':
    main()
