using System;
using System.IO;
using System.IO.Pipes;
using System.Security.AccessControl;
using System.Security.Principal;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using System.Web.Script.Serialization;

namespace AgenteNexus
{
    /// <summary>
    /// Operações locais da bandeja. A credencial fica no serviço.
    ///
    /// ## Por que a bandeja não grava a configuração sozinha
    ///
    /// A bandeja roda como o usuário, sem elevação. A configuração e o token
    /// ficam numa pasta que só SYSTEM e Administradores leem. Em vez de pedir
    /// UAC e abrir um segundo processo elevado (o fluxo antigo), a bandeja
    /// pede ao serviço por este canal, e o serviço decide se autoriza.
    /// </summary>
    internal sealed class CanalLocal : IDisposable
    {
        private const string Nome = "NexusAgente.Painel.v1";
        private const int Limite = 4096;
        private const PipeAccessRights DireitosCliente = PipeAccessRights.ReadData | PipeAccessRights.WriteData
            | PipeAccessRights.ReadPermissions | PipeAccessRights.Synchronize;
        private readonly object _acesso = new object();
        private NamedPipeServerStream _atual;
        private bool _encerrado;
        private readonly Action _aoVincular;

        internal CanalLocal(Action aoVincular)
        {
            _aoVincular = aoVincular;
        }

        private sealed class Pedido
        {
            public string Operacao { get; set; }
            public string Valor { get; set; }
            public string Servidor { get; set; }
            public string Senha { get; set; }
        }

        internal sealed class Resposta
        {
            public bool Ok { get; set; }
            public StatusVinculo Status { get; set; }
            public string Mensagem { get; set; }
        }

        internal void Rodar()
        {
            try
            {
                var permissoes = new PipeSecurity();
                permissoes.SetAccessRuleProtection(true, false);
                permissoes.SetOwner(DadosProtegidos.Sistema);
                permissoes.AddAccessRule(new PipeAccessRule(DadosProtegidos.Sistema,
                    PipeAccessRights.FullControl, AccessControlType.Allow));
                permissoes.AddAccessRule(new PipeAccessRule(new SecurityIdentifier(WellKnownSidType.InteractiveSid, null),
                    DireitosCliente, AccessControlType.Allow));
                using (var servidor = new NamedPipeServerStream(Nome, PipeDirection.InOut, 1, PipeTransmissionMode.Byte,
                    PipeOptions.Asynchronous, Limite, Limite, permissoes))
                {
                    lock (_acesso)
                    {
                        if (_encerrado) return;
                        _atual = servidor;
                    }
                    while (true)
                    {
                        servidor.WaitForConnection();
                        try
                        {
                            var resposta = Processar(servidor, Ler<Pedido>(servidor, 1500), _aoVincular);
                            Escrever(servidor, resposta);
                            // Disconnect descarta dados ainda não lidos. Aguarda a confirmação do cliente.
                            LerBytes(servidor, 1, DateTime.UtcNow.AddMilliseconds(600));
                        }
                        catch (Exception ex)
                        {
                            if (!(ex is IOException || ex is TimeoutException || ex is UnauthorizedAccessException
                                || ex is ArgumentException || ex is InvalidOperationException)) throw;
                        }
                        finally
                        {
                            if (servidor.IsConnected) servidor.Disconnect();
                        }
                    }
                }
            }
            catch (Exception ex)
            {
                lock (_acesso)
                    if (!_encerrado) ServicoAgente.Registrar("Canal local da bandeja indisponível: " + ex.GetType().Name);
            }
        }

        private static Resposta Processar(NamedPipeServerStream servidor, Pedido pedido, Action aoVincular)
        {
            string identidade = null;
            servidor.RunAsClient(() =>
            {
                using (var usuario = WindowsIdentity.GetCurrent(true))
                {
                    if (usuario != null && usuario.IsAuthenticated && !usuario.IsSystem
                        && new WindowsPrincipal(usuario).IsInRole(new SecurityIdentifier(WellKnownSidType.InteractiveSid, null)))
                        identidade = usuario.Name;
                }
            });
            if (identidade == null || pedido == null) return new Resposta();

            switch (pedido.Operacao)
            {
                case "status":
                    string erro;
                    var cfg = Configuracao.Carregar(out erro);
                    return new Resposta { Ok = true, Status = EstadoPainel.Gerar(cfg, erro) };
                case "vincular":
                    var vinculo = ExecutarVinculo(pedido.Servidor, pedido.Valor, pedido.Senha);
                    if (vinculo.Ok && aoVincular != null) aoVincular();
                    return vinculo;
                case "termo":
                    return new Resposta { Ok = ConfirmarTermo(pedido.Valor, identidade) };
                default:
                    return new Resposta();
            }
        }

        /// <summary>
        /// Vincula a máquina a um servidor com um código de instalação.
        ///
        /// Primeira configuração (sem vínculo ativo): liberada para o usuário
        /// da estação — é o que o técnico faz ao instalar. Troca de um vínculo
        /// que já funciona: só com a senha do agente validada pelo Nexus atual.
        /// </summary>
        private static Resposta ExecutarVinculo(string servidor, string codigo, string senha)
        {
            servidor = (servidor ?? "").Trim().TrimEnd('/');
            codigo = (codigo ?? "").Trim();
            Uri url;
            if (servidor.Length > 300 || !Uri.TryCreate(servidor, UriKind.Absolute, out url)
                || (url.Scheme != Uri.UriSchemeHttp && url.Scheme != Uri.UriSchemeHttps)
                || !string.IsNullOrEmpty(url.UserInfo) || !string.IsNullOrEmpty(url.Query) || !string.IsNullOrEmpty(url.Fragment))
                return new Resposta { Mensagem = "Informe o endereço completo do Nexus, começando com https:// ou http://." };
            // Código de instalação é opcional no 1.2: sem ele, a máquina entra
            // na fila de aprovação (ou é aprovada pelo domínio, se a TI permitir).
            if (codigo.Length > 64 || (codigo.Length > 0 && codigo.Length < 4))
                return new Resposta { Mensagem = "Código de instalação inválido." };
            if ((senha ?? "").Length > 128)
                return new Resposta { Mensagem = "Senha inválida." };

            string erro;
            var atual = Configuracao.Carregar(out erro);
            if (erro != null) return new Resposta { Mensagem = erro };
            bool vinculado = atual != null && atual.AtivoId > 0 && !atual.RegistroPendente;
            if (vinculado)
            {
                switch (Comandos.AutorizarTroca(atual, senha))
                {
                    case Comandos.Autorizacao.SenhaIncorreta:
                        return new Resposta { Mensagem = "Senha do agente incorreta." };
                    case Comandos.Autorizacao.SemSenhaDefinida:
                        return new Resposta { Mensagem = "Para trocar o vínculo por aqui, defina a senha do agente no Nexus "
                            + "(Administração → Agente Nexus). Um administrador também pode executar "
                            + "\"agente.exe registrar --servidor URL --codigo CÓDIGO\" num prompt elevado." };
                    case Comandos.Autorizacao.ServidorIndisponivel:
                        return new Resposta { Mensagem = "O Nexus atual não respondeu, e a troca precisa da autorização dele. "
                            + "Tente de novo, ou peça a um administrador para executar \"agente.exe registrar\" num prompt elevado." };
                }
            }

            int r;
            try { r = Comandos.Registrar(url.AbsoluteUri.TrimEnd('/'), codigo); }
            catch (Exception ex)
            {
                ServicoAgente.Registrar("Falha ao vincular pela bandeja: " + ex.GetType().Name);
                return new Resposta { Mensagem = "Não foi possível concluir o vínculo. Detalhes no servico.log." };
            }
            ServicoAgente.Registrar("Vínculo solicitado pela bandeja: resultado " + r);
            if (r == 0) return new Resposta { Ok = true, Mensagem = "Máquina aprovada e vinculada. A primeira coleta já foi solicitada." };
            var depois = Configuracao.Carregar();
            if (r == 3 && depois != null && depois.EstadoDispositivo == "pendente")
                return new Resposta { Ok = true, Mensagem = "Máquina enviada para aprovação no Nexus. Código de conferência: "
                    + depois.CodigoConferencia + ". Assim que a TI aprovar, a coleta começa sozinha." };
            if (r == 3 && depois != null && !string.IsNullOrEmpty(depois.MensagemDispositivo))
                return new Resposta { Ok = true, Mensagem = depois.MensagemDispositivo };
            if (r == 3) return new Resposta { Ok = true, Mensagem = "O servidor não respondeu agora. O agente tenta de novo sozinho." };
            return new Resposta { Mensagem = string.IsNullOrEmpty(codigo)
                ? "O Nexus exige um código de instalação. Gere um em Administração › Agente Nexus."
                : "O Nexus recusou a inscrição. Confira o código e o endereço do servidor." };
        }

        private static bool ConfirmarTermo(string codigo, string identidade)
        {
            string[] partes = identidade.Split('\\');
            if (!Regex.IsMatch(codigo ?? "", @"^[A-Z2-9]{10}$") || partes.Length != 2
                || string.Equals(partes[0], Environment.MachineName, StringComparison.OrdinalIgnoreCase)
                || string.Equals(partes[0], "NT AUTHORITY", StringComparison.OrdinalIgnoreCase)) return false;

            var cfg = Configuracao.Carregar();
            string token;
            try { token = Vinculo.Credencial(cfg); }
            catch (Exception) { return false; }
            Uri destino;
            if (string.IsNullOrEmpty(token) || !Uri.TryCreate(cfg.Url("/agente/termo-entrega/confirmar"), UriKind.Absolute, out destino)
                || destino.Scheme != Uri.UriSchemeHttps || !string.IsNullOrEmpty(destino.UserInfo)) return false;
            try
            {
                string assinatura;
                using (var hmac = new System.Security.Cryptography.HMACSHA256(Encoding.UTF8.GetBytes(token)))
                {
                    var mensagem = Encoding.UTF8.GetBytes("nexus.termo.v1\n" + codigo + "\n" + identidade);
                    assinatura = BitConverter.ToString(hmac.ComputeHash(mensagem)).Replace("-", "").ToLowerInvariant();
                }
                Canal.Post(destino.AbsoluteUri, Canal.Json(new { codigo = codigo, usuario_windows = identidade, assinatura = assinatura }), token, false);
                return true;
            }
            catch (Exception) { return false; }
        }

        private static void Escrever(Stream fluxo, object dados)
        {
            byte[] payload = Encoding.UTF8.GetBytes(new JavaScriptSerializer().Serialize(dados));
            if (payload.Length > Limite) throw new ArgumentException();
            var quadro = new byte[4 + payload.Length];
            Buffer.BlockCopy(BitConverter.GetBytes(payload.Length), 0, quadro, 0, 4);
            Buffer.BlockCopy(payload, 0, quadro, 4, payload.Length);
            fluxo.Write(quadro, 0, quadro.Length);
        }

        private static byte[] LerBytes(PipeStream fluxo, int tamanho, DateTime prazo)
        {
            var dados = new byte[tamanho];
            int posicao = 0;
            while (posicao < tamanho)
            {
                TimeSpan restante = prazo - DateTime.UtcNow;
                if (restante <= TimeSpan.Zero) throw new TimeoutException();
                var leitura = Task<int>.Factory.FromAsync(
                    fluxo.BeginRead, fluxo.EndRead, dados, posicao, tamanho - posicao, null);
                try
                {
                    if (!leitura.Wait(restante)) throw new TimeoutException();
                }
                catch (AggregateException)
                {
                    leitura.GetAwaiter().GetResult();
                    throw;
                }
                int recebido = leitura.Result;
                if (recebido == 0) throw new EndOfStreamException();
                posicao += recebido;
            }
            return dados;
        }

        private static T Ler<T>(PipeStream fluxo, int milissegundos)
        {
            var prazo = DateTime.UtcNow.AddMilliseconds(milissegundos);
            int tamanho = BitConverter.ToInt32(LerBytes(fluxo, 4, prazo), 0);
            if (tamanho < 1 || tamanho > Limite) throw new ArgumentException();
            return new JavaScriptSerializer().Deserialize<T>(Encoding.UTF8.GetString(LerBytes(fluxo, tamanho, prazo)));
        }

        private static Resposta Chamar(Pedido pedido, int tempo, int conectar = 250)
        {
            try
            {
                using (var cliente = new NamedPipeClientStream(".", Nome, DireitosCliente,
                    PipeOptions.Asynchronous, TokenImpersonationLevel.Identification, HandleInheritability.None))
                {
                    cliente.Connect(conectar);
                    var dono = cliente.GetAccessControl().GetOwner(typeof(SecurityIdentifier));
                    if (!DadosProtegidos.Sistema.Equals(dono)) return new Resposta();
                    Escrever(cliente, pedido);
                    var resposta = Ler<Resposta>(cliente, tempo) ?? new Resposta();
                    try { cliente.WriteByte(1); }
                    catch (IOException) { }
                    return resposta;
                }
            }
            catch (Exception) { return new Resposta(); }
        }

        internal static StatusVinculo Status()
        {
            if (Modo.Autonomo)
            {
                string erro;
                var cfg = Configuracao.Carregar(out erro);
                return EstadoPainel.Gerar(cfg, erro);
            }
            return Chamar(new Pedido { Operacao = "status" }, 400).Status ?? EstadoPainel.Ler()
                ?? new StatusVinculo { Erro = "A configuração do agente ainda não pôde ser consultada." };
        }

        internal static Resposta Vincular(string servidor, string codigo, string senha)
        {
            if (Modo.Autonomo)
            {
                var local = ExecutarVinculo(servidor, codigo, senha);
                if (local.Ok && ServicoAgente.Local != null) ServicoAgente.Local.Acordar();
                return local;
            }
            // Coleta do hardware + registro + validação da senha: até ~70 s.
            var r = Chamar(new Pedido { Operacao = "vincular", Servidor = servidor, Valor = codigo, Senha = senha }, 75000, 2000);
            if (r.Mensagem == null && !r.Ok)
                r.Mensagem = "O serviço do agente não respondeu. Confira se ele está em execução.";
            return r;
        }

        internal static bool EnviarTermo(string codigo)
        {
            if (Modo.Autonomo)
                using (var usuario = WindowsIdentity.GetCurrent())
                    return ConfirmarTermo(codigo, usuario.Name);
            return Chamar(new Pedido { Operacao = "termo", Valor = codigo }, 35000).Ok;
        }

        public void Dispose()
        {
            lock (_acesso)
            {
                _encerrado = true;
                if (_atual != null) _atual.Dispose();
            }
        }
    }
}
