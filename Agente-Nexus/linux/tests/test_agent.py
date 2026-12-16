import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

from nexus_agent import core, daemon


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

    def test_configuracao_exige_root_e_preserva_vinculo_apos_reinicio(self):
        with tempfile.TemporaryDirectory() as folder:
            agent = daemon.Agent(folder)
            pedido = {'operacao': 'configurar', 'servidor': 'https://nexus.test', 'codigo': '123456'}
            with self.assertRaises(core.AgentError):
                agent.handle(pedido, 1000)
            with patch.object(daemon, 'api', return_value={'ok': True, 'token': 'secreto', 'ativo_id': 15}), \
                    patch.object(daemon, 'collect', return_value={'serial': 'S01', 'hostname': 'PC01'}):
                agent.handle(pedido, 0)
            self.assertTrue(agent.wake.is_set())
            self.assertNotIn('token', json.dumps(agent.public()))
            reloaded = daemon.Agent(folder)
            self.assertEqual(reloaded.config['ativo_id'], 15)
            self.assertEqual(reloaded.config['token'], 'secreto')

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
