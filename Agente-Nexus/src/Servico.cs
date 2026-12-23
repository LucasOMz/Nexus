// =====================================================================
// Serviço Windows — o coração do agente
// =====================================================================
//
// ## Por que serviço, e não tarefa agendada
//
// Tarefa agendada depende de: política de grupo que não desabilite, tarefa que
// não seja apagada por política de segurança, antivírus que não bloqueie, e
// ninguém precisa saber quando ela falha.
//
// Serviço tem o que a tarefa não tem:
//
//   * `restart on failure` nativo do SCM — o Windows reinicia sozinho
//   * aparece em `services.msc`, status visível
//   * sobe no boot sem depender de sessão
//   * log de erro no Event Viewer
//
// ## Quem está logado, visto de dentro de um serviço
//
// `Win32_ComputerSystem.UserName` vem **vazio** quando consultado como
// SYSTEM — ele lê a sessão do processo, e o serviço não tem uma.
//
// A solução é `WTSEnumerateSessions`, que pergunta ao Terminal Services quais
// sessões existem e quem está em cada uma. Funciona de dentro do serviço,
// porque não depende da sessão do chamador.
//
// Isso torna a tarefa de logon **opcional** — o serviço já responde sozinho.
// Ela fica como refinamento para máquina compartilhada.
//
// =====================================================================

using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using System.ServiceProcess;
using System.Threading;

namespace AgenteNexus
{
    /// <summary>Quem usa esta máquina.</summary>
    public static class Sessoes
    {
        /// <summary>
        /// Último usuário que fez logon interativo, como `DOMINIO\usuario`.
        ///
        /// ## Por que registro, e não WTS
        ///
        /// A versão anterior usava `WTSEnumerateSessions` + P/Invoke. Ela
        /// devolveu `界慣s` — lixo de memória lido como UTF-16. Ponteiro,
        /// buffer e liberação manual: três lugares para errar, e nenhum
        /// deles testável sem a máquina na frente.
        ///
        /// O registro entrega o mesmo dado como **texto simples**. Não há o
        /// que decodificar errado.
        ///
        /// Limitação: é o **último logon**, não "quem está na tela agora".
        /// Em máquina compartilhada pode ficar desatualizado até o próximo
        /// logon — preço honesto por confiabilidade.
        /// </summary>
        public static List<string> UsuariosAtivos()
        {
            var saida = new List<string>();
            try
            {
                using (var chave = Microsoft.Win32.Registry.LocalMachine.OpenSubKey(
                    @"SOFTWARE\Microsoft\Windows\CurrentVersion\Authentication\LogonUI"))
                {
                    if (chave != null)
                    {
                        object valor = chave.GetValue("LastLoggedOnUser");
                        if (valor != null)
                        {
                            string usuario = valor.ToString().Trim();
                            // O registro às vezes vem como `DOMINIO\usuario`,
                            // às vezes só o nome. Ambos servem.
                            // `.\Lucas` significa "usuário local". O prefixo
                            // nao ajuda ninguem na tela.
                            if (usuario.StartsWith(".\\")) usuario = usuario.Substring(2);
                            if (usuario.Length > 0) saida.Add(usuario);
                        }
                    }
                }
            }
            catch (Exception) { }
            return saida;
        }
    }

    /// <summary>O serviço propriamente dito.</summary>
    public class ServicoAgente : ServiceBase
    {
        private Thread _thread;
        private CanalLocal _canalLocal;
        private volatile bool _rodando;
        private readonly ManualResetEventSlim _parar = new ManualResetEventSlim();
        internal const int SincronizarAgora = 128;
        private readonly AutoResetEvent _pedidoManual = new AutoResetEvent(false);
        private readonly System.Diagnostics.Stopwatch _ultimoPedido = new System.Diagnostics.Stopwatch();

        protected override void OnCustomCommand(int comando)
        {
            if (comando != SincronizarAgora || !_rodando) return;
            lock (_ultimoPedido)
            {
                if (_ultimoPedido.IsRunning && _ultimoPedido.Elapsed < TimeSpan.FromSeconds(30)) return;
                _ultimoPedido.Restart();
                _pedidoManual.Set();
            }
        }
        // O intervalo entre inventários vem do Nexus (Administração → Agente
        // Nexus), na resposta de cada envio: `Configuracao.MinutosEntreColetas`.
        // 60 minutos enquanto o servidor nunca respondeu. A coleta é barata
        // quando o hardware não muda: o servidor compara o hash e só atualiza.

        public ServicoAgente()
        {
            ServiceName = "NexusAgente";
            CanStop = true;
            CanShutdown = true;
            AutoLog = true;
        }

        protected override void OnStart(string[] args)
        {
            _rodando = true;
            _parar.Reset();
            if (!Modo.Autonomo)
            {
                _canalLocal = new CanalLocal(() => _pedidoManual.Set());
                new Thread(_canalLocal.Rodar) { IsBackground = true }.Start();
            }
            _thread = new Thread(Laco);
            _thread.IsBackground = true;
            _thread.Start();
        }

        protected override void OnStop()
        {
            _rodando = false;
            _parar.Set();
            if (_canalLocal != null) _canalLocal.Dispose();
            // Espera o ciclo atual terminar antes de morrer: um envio pela
            // metade deixa o servidor com inventário parcial.
            if (_thread != null && !_thread.Join(TimeSpan.FromSeconds(30)))
                _thread.Abort();
        }

        // ---- modo de teste: o mesmo laço, dentro do processo da bandeja ----

        /// <summary>O laço em execução na bandeja (modo de teste), ou nulo.</summary>
        internal static ServicoAgente Local;

        internal void IniciarLocal() { OnStart(null); }
        internal void PararLocal() { OnStop(); }
        internal void SolicitarColeta() { OnCustomCommand(SincronizarAgora); }
        internal void Acordar() { if (_rodando) _pedidoManual.Set(); }

        protected override void OnShutdown()
        {
            OnStop();
            base.OnShutdown();
        }

        /// <summary>
        /// O laço de coleta.
        ///
        /// ## O atraso inicial aleatório
        ///
        /// Sem ele, 3.000 máquinas que reiniciam juntas às 8h mandam tudo no
        /// mesmo minuto. O atraso espalha a primeira coleta.
        ///
        /// ## Por que não dorme 12 h de uma vez
        ///
        /// Dormir o intervalo inteiro impede o `OnStop` de responder. Aqui o
        /// sono é em fatias de 1 minuto, e o `_rodando` é conferido a cada
        /// fatia — parar o serviço leva no máximo 1 minuto.
        /// </summary>
        /// <summary>
        /// Grava uma linha no log do servico.
        ///
        /// Vai para arquivo, e nao para o Event Log: escrever no Event Log
        /// como LocalSystem funciona, mas consultar exige administrador — e
        /// o log precisa ser lido justamente quando algo deu errado.
        /// </summary>
        internal static void Registrar(string texto)
        {
            try
            {
                string pasta = Operacao.PastaDados();
                System.IO.Directory.CreateDirectory(pasta);
                string arquivo = System.IO.Path.Combine(pasta, "servico.log");

                // Roda a partir de 512 KB: log de servico nao pode crescer
                // para sempre numa maquina que fica meses ligada.
                var info = new System.IO.FileInfo(arquivo);
                if (info.Exists && info.Length > 512 * 1024)
                    System.IO.File.WriteAllText(arquivo, "");

                System.IO.File.AppendAllText(
                    arquivo,
                    DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss")
                        + "  " + texto + Environment.NewLine);
            }
            catch (Exception) { /* se o log falhar, nao derruba o servico */ }
        }

        private sealed class ConsultaAcoes
        {
            public AcaoRecebida acao { get; set; }
        }

        private sealed class AcaoRecebida
        {
            public int id { get; set; }
            public string tipo { get; set; }
        }

        private sealed class ResultadoPendente
        {
            public int id { get; set; }
            public string resultado { get; set; }
        }

        private ResultadoPendente _resultadoPendente;
        private string _credencialResultado;

        private void ConsultarAcoes()
        {
            try
            {
                var cfg = Configuracao.Carregar();
                if (cfg == null || cfg.AtivoId <= 0 || cfg.RegistroPendente) return;
                string token = Vinculo.Credencial(cfg);
                if (string.IsNullOrEmpty(token)) return;
                // Identifica o vínculo, não a credencial: a sessão do 1.2 muda a cada hora.
                string vinculo = cfg.AtivoId + "/" + cfg.DispositivoId;

                if (_resultadoPendente != null)
                {
                    var pendente = _resultadoPendente;
                    _resultadoPendente = null;
                    bool mesmoAgente = string.Equals(_credencialResultado, vinculo, StringComparison.Ordinal);
                    _credencialResultado = null;
                    if (mesmoAgente)
                        EnviarResultado(cfg, token, pendente);
                }

                if (!_rodando) return;
                string json = Canal.Post(cfg.Url("/agente/acoes/consultar"), "{}", token);
                var consulta = new System.Web.Script.Serialization.JavaScriptSerializer()
                    .Deserialize<ConsultaAcoes>(json);
                if (!_rodando || consulta == null || consulta.acao == null || consulta.acao.id <= 0) return;

                string resultado = ExecutarAcao(consulta.acao.tipo);
                if (resultado == null) return;
                var resposta = new ResultadoPendente { id = consulta.acao.id, resultado = resultado };
                try
                {
                    EnviarResultado(cfg, token, resposta);
                }
                catch (Exception)
                {
                    _resultadoPendente = resposta;
                    _credencialResultado = vinculo;
                }
            }
            catch (Exception)
            {
                // Um servidor antigo ou indisponível não interrompe a coleta periódica.
            }
        }

        private static void EnviarResultado(Configuracao cfg, string token, ResultadoPendente resultado)
        {
            Canal.Post(cfg.Url("/agente/acoes/resultado"), Canal.Json(resultado), token);
        }

        private static string ExecutarAcao(string tipo)
        {
            switch (tipo)
            {
                case "coletar":
                    try
                    {
                        Comandos.EnviarSilencioso();
                        return "coleta_enviada";
                    }
                    catch (Exception)
                    {
                        return "falha_coleta";
                    }
                case "testar_comunicacao":
                    // O resultado só existe no Nexus se o agente responder pela API.
                    return "comunicacao_ok";
                case "status_servico":
                    if (Modo.Autonomo) return "servico_em_execucao";
                    try
                    {
                        using (var servico = new ServiceController("NexusAgente"))
                            return servico.Status == ServiceControllerStatus.Running
                                ? "servico_em_execucao"
                                : "falha_status";
                    }
                    catch (Exception)
                    {
                        return "falha_status";
                    }
                default:
                    return null;
            }
        }

        private void Laco()
        {
            var rng = new Random();
            string erro;
            var configuracaoInicial = Configuracao.Carregar(out erro);
            EstadoPainel.Publicar(configuracaoInicial, erro);
            var sinais = new WaitHandle[] { _parar.WaitHandle, _pedidoManual };
            bool manual = false;
            if (!PrimeiroEnvioPendente(configuracaoInicial))
            {
                // Espalha os envios das estações já inventariadas após o boot.
                int atrasoInicial = rng.Next(0, 15);
                manual = WaitHandle.WaitAny(sinais, TimeSpan.FromSeconds(rng.Next(0, 60))) == 1;
                for (int i = 0; i < atrasoInicial && _rodando && !manual; i++)
                {
                    ConsultarAcoes();
                    manual = WaitHandle.WaitAny(sinais, TimeSpan.FromMinutes(1)) == 1;
                }
            }

            while (_rodando)
            {
                bool forcarSoftware = manual || _pedidoManual.WaitOne(0);
                manual = false;
                var cfg = Configuracao.Carregar();
                if (cfg == null)
                {
                    manual = WaitHandle.WaitAny(sinais, TimeSpan.FromSeconds(5)) == 1;
                    continue;
                }

                bool primeiro = PrimeiroEnvioPendente(cfg);
                try
                {
                    // Inscrição, conferência de clone (imagem/sysprep) e fila de
                    // aprovação. Enquanto a TI não aprova, consulta a situação a
                    // cada minuto ou dois; aprovada, a coleta começa na hora.
                    bool recemAprovada;
                    if (!Vinculo.Garantir(out recemAprovada))
                    {
                        manual = WaitHandle.WaitAny(sinais, TimeSpan.FromSeconds(rng.Next(60, 121))) == 1;
                        continue;
                    }
                    if (recemAprovada) forcarSoftware = true;
                    Comandos.EnviarSilencioso();

                    // Software tem relógio próprio: `EnviarSoftwareSeVencido`
                    // só envia quando o intervalo de software passou, então
                    // conferir aqui e na espera abaixo não gera envio dobrado.
                    // O intervalo vem do servidor; 1 hora e o padrao quando ele nunca
                    // respondeu (primeira instalacao, servidor fora do ar).
                    var cfgAtual = Configuracao.Carregar();
                    int horas = cfgAtual != null && cfgAtual.IntervaloSoftwareHoras > 0
                        ? cfgAtual.IntervaloSoftwareHoras
                        : 1;
                    if (forcarSoftware && cfgAtual != null)
                        Comandos.EnviarSoftwareComAviso(cfgAtual, Vinculo.Credencial(cfgAtual));
                    else
                        Comandos.EnviarSoftwareSeVencido(horas);
                }
                catch (Exception ex)
                {
                    EstadoLocal.Gravar(false, ex.Message);
                    Registrar("Falha ao enviar o inventário: " + ex.Message);
                    if (primeiro)
                    {
                        manual = WaitHandle.WaitAny(sinais, TimeSpan.FromSeconds(rng.Next(45, 76))) == 1;
                        continue;
                    }
                }

                ConsultarAcoes();

                // Dorme em fatias de 1 minuto: cada fatia consulta as ações
                // remotas (coleta imediata pedida no Nexus) e deixa o OnStop
                // responder rápido. O prazo é relido a cada fatia, então um
                // intervalo menor recebido do Nexus vale já neste ciclo.
                var inicioEspera = DateTime.UtcNow;
                while (_rodando)
                {
                    var corrente = Configuracao.Carregar();
                    if (corrente != null && (corrente.RegistroPendente || corrente.AtivoId <= 0)) break;
                    int minutos = corrente == null ? 60 : corrente.MinutosEntreColetas();
                    var restante = inicioEspera.AddMinutes(minutos) - DateTime.UtcNow;
                    if (restante <= TimeSpan.Zero) break;
                    manual = WaitHandle.WaitAny(sinais, restante < TimeSpan.FromMinutes(1) ? restante : TimeSpan.FromMinutes(1)) == 1;
                    if (!_rodando || manual) break;
                    if (DateTime.UtcNow - inicioEspera >= TimeSpan.FromMinutes(minutos)) continue;
                    ConsultarAcoes();
                    // Software com intervalo menor que o do inventário não
                    // espera o próximo inventário. A checagem é só uma data.
                    Comandos.EnviarSoftwareSeVencido(corrente != null && corrente.IntervaloSoftwareHoras > 0
                        ? corrente.IntervaloSoftwareHoras : 1);
                }
            }
        }

        internal static bool PrimeiroEnvioPendente(Configuracao cfg)
        {
            return cfg == null || cfg.RegistroPendente || cfg.AtivoId <= 0
                || string.IsNullOrEmpty(EstadoLocal.Ler().UltimoSucesso);
        }
    }

    /// <summary>Ponto de entrada quando o SCM inicia o processo.</summary>
    public static class EntradaServico
    {
        public static void Rodar()
        {
            ServiceBase.Run(new ServicoAgente());
        }
    }
}
