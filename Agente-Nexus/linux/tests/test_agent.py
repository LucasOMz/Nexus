import base64
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

from nexus_agent import core, daemon


class NexusFalso:
    """Nexus mínimo que confere as assinaturas como o servidor de verdade."""

    def __init__(self):
        self.aprovado = False
        self.chaves = {}
        self.desafios = set()
        self.sessoes = 0
        self.inventarios = []
        falso = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def responder(self, codigo, corpo):
                self.send_response(codigo)
                self.send_header('Content-Type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps(corpo).encode())

            def do_POST(self):
                d = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                if self.path.endswith('/agente/dispositivos'):
                    texto = f"nexus.inscricao.v1\n{d['chave']}\n{d['hostname']}\n{d['serial']}"
                    if not falso.confere(d['chave'], texto, d['assinatura']):
                        return self.responder(401, {'detail': 'assinatura_invalida'})
                    falso.chaves[d['chave']] = 6 + len(falso.chaves) + 1
                    return self.responder(200, falso.estado(falso.chaves[d['chave']]))
                if self.path.endswith('/desafio'):
                    resposta = falso.estado(d['dispositivo_id'])
                    if falso.aprovado:
                        resposta['desafio'] = f'd{len(falso.desafios)}'
                        falso.desafios.add(resposta['desafio'])
                    return self.responder(200, resposta)
                if self.path.endswith('/sessao'):
                    chave = next(k for k, v in falso.chaves.items() if v == d['dispositivo_id'])
                    texto = f"nexus.sessao.v1\n{d['dispositivo_id']}\n{d['desafio']}"
                    if d['desafio'] not in falso.desafios or not falso.confere(chave, texto, d['assinatura']):
                        return self.responder(401, {'detail': 'assinatura_invalida'})
                    falso.desafios.discard(d['desafio'])
                    falso.sessoes += 1
                    return self.responder(200, {'token': f'sessao-{falso.sessoes}', 'validade_segundos': 3600})
                if self.path.endswith('/inventario'):
                    falso.inventarios.append(self.headers.get('Authorization'))
                return self.responder(200, {'ok': True})

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.url = f'http://127.0.0.1:{self.server.server_port}'

    def estado(self, dispositivo):
        return {'dispositivo_id': dispositivo, 'estado': 'aprovado' if self.aprovado else 'pendente',
                'mensagem': 'A TI precisa aprovar esta máquina no Nexus.', 'codigo_conferencia': 'ABCD-EFGH',
                'ativo_id': 42 if self.aprovado else None}

    @staticmethod
    def confere(chave, texto, assinatura):
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ec

        def b64(v):
            return base64.urlsafe_b64decode(v + '=' * (-len(v) % 4))
        x, y = chave.removeprefix('P256:').split('.')
        publica = ec.EllipticCurvePublicNumbers(int.from_bytes(b64(x), 'big'), int.from_bytes(b64(y), 'big'),
                                                ec.SECP256R1()).public_key()
        try:
            publica.verify(b64(assinatura), texto.encode(), ec.ECDSA(hashes.SHA256()))
            return True
        except InvalidSignature:
            return False

    def __enter__(self):
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *_):
        self.server.shutdown()
        self.server.server_close()


class AgentTests(unittest.TestCase):
    def test_coleta_real_no_linux(self):
        data = core.collect()
        self.assertTrue(data['serial'])
        self.assertTrue(data['hostname'])
        self.assertGreater(data['basico']['ram_gb'], 0)
        self.assertIsInstance(data['detalhes']['rede'], list)
        self.assertNotIn('armazenamento_gb', data['basico'])

    def test_url_sem_credenciais_e_dados_privados_protegidos(self):
        for server in ('file:///etc/passwd', 'https://user:senha@nexus.test', 'https://nexus.test/#/home'):
            with self.assertRaises(core.AgentError):
                core.normalize_server(server)
        self.assertEqual(core.normalize_server('https://nexus.test/api/v1/'), 'https://nexus.test')
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'config.json'
            core.atomic_json(path, {'token': 'ficticio'})
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_configuracao_exige_root(self):
        with tempfile.TemporaryDirectory() as folder:
            agent = daemon.Agent(folder)
            with self.assertRaises(core.AgentError):
                agent.handle({'operacao': 'configurar', 'servidor': 'https://nexus.test'}, 1000)

    def test_fila_de_aprovacao_sessao_assinada_e_clone(self):
        """Inscrição sem código → pendente; aprovação no Nexus → sessão e envio."""
        with NexusFalso() as nexus, tempfile.TemporaryDirectory() as folder:
            agent = daemon.Agent(folder)
            dados = {'serial': 'S01', 'hostname': 'PC01', 'basico': {}, 'detalhes': {}}
            impressao = {'machine_id': 'a' * 32, 'uuid': '4C4C4544-0042-3510-8051-B7C04F4A3232'}
            with patch.object(daemon, 'collect', return_value=dados), \
                    patch.object(daemon.identity, 'fingerprint', return_value=impressao), \
                    patch.object(daemon, 'software', return_value=[]):
                r = agent.handle({'operacao': 'configurar', 'servidor': nexus.url}, 0)
                self.assertIn('aprovação', r['mensagem'])
                self.assertEqual(agent.public()['estado'], 'pendente')
                self.assertEqual(agent.public()['conferencia'], 'ABCD-EFGH')
                chave = Path(folder) / 'chave.pem'
                self.assertEqual(chave.stat().st_mode & 0o777, 0o600)
                self.assertNotIn('PRIVATE', json.dumps(agent.public()))
                self.assertEqual(agent.ensure(), (False, False))

                nexus.aprovado = True
                agent.next_check = 0
                self.assertEqual(agent.ensure(), (True, True))
                self.assertEqual(agent.config['ativo_id'], 42)
                token = agent.credential()
                self.assertEqual(token, 'sessao-1')
                agent.send_collection({**agent.config, 'token': token})
                self.assertEqual(nexus.inventarios, ['Bearer sessao-1'])

                # Vínculo sobrevive ao reinício do serviço (só a sessão é refeita).
                reloaded = daemon.Agent(folder)
                self.assertEqual(reloaded.config['dispositivo_id'], 7)
                self.assertEqual(reloaded.credential(), 'sessao-2')

            # Mesma configuração em outro hardware (imagem do WDS): identidade nova.
            outra = {'machine_id': 'b' * 32, 'uuid': '4C4C4544-0042-3510-8051-B7C04F4A9999'}
            nexus.aprovado = False
            with patch.object(daemon, 'collect', return_value={**dados, 'serial': 'S02'}), \
                    patch.object(daemon.identity, 'fingerprint', return_value=outra):
                clone = daemon.Agent(folder)
                self.assertEqual(clone.ensure(), (False, False))
                self.assertEqual(len(nexus.chaves), 2)
                self.assertNotIn('ativo_id', clone.config)

    def test_envio_real_por_http_e_tres_acoes_remotas(self):
        received = []
        actions = [{'id': 1, 'tipo': 'coletar'}, {'id': 2, 'tipo': 'testar_comunicacao'},
                   {'id': 3, 'tipo': 'status_servico'}]

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_POST(self):
                data = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                received.append((self.path, data, self.headers.get('Authorization')))
                response = {'ok': True}
                if self.path.endswith('/consultar'):
                    response = {'acao': actions.pop(0) if actions else None}
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps(response).encode())

        with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server, tempfile.TemporaryDirectory() as folder:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            agent = daemon.Agent(folder)
            config = {'servidor': f'http://127.0.0.1:{server.server_port}', 'token': 'teste', 'ativo_id': 1}
            with patch.object(daemon, 'software', return_value=[{'nome': 'Firefox', 'versao': '1'}]):
                self.assertEqual(agent.send_collection(config), 3600)
                for _ in range(3):
                    agent.remote(config)
            outcomes = [data['resultado'] for route, data, _ in received if route.endswith('/resultado')]
            self.assertEqual(outcomes, ['coleta_enviada', 'comunicacao_ok', 'servico_em_execucao'])
            self.assertTrue(all(header == 'Bearer teste' for _, _, header in received))
            self.assertTrue(agent.public()['sucesso_em'])
            self.assertIsNone(agent.pending)
            server.shutdown()

    def test_status_responde_enquanto_operacao_esta_em_andamento(self):
        with tempfile.TemporaryDirectory() as folder:
            agent = daemon.Agent(folder)
            with agent.operation_lock:
                result = []
                thread = threading.Thread(target=lambda: result.append(agent.public()))
                thread.start()
                thread.join(1)
                self.assertFalse(thread.is_alive())
                self.assertTrue(result)

    def test_pedido_manual_tem_limite_e_token_nao_e_exposto(self):
        with tempfile.TemporaryDirectory() as folder:
            agent = daemon.Agent(folder)
            agent.config = {'token': 'privado', 'servidor': 'https://nexus.test', 'ativo_id': 1}
            agent.handle({'operacao': 'sincronizar'}, os.getuid())
            self.assertTrue(agent.wake.is_set())
            with self.assertRaises(core.AgentError):
                agent.handle({'operacao': 'sincronizar'}, os.getuid())


if __name__ == '__main__':
    unittest.main()
