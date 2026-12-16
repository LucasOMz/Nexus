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
    /// <summary>Operações locais da bandeja. A credencial fica no serviço.</summary>
    internal sealed class CanalLocal : IDisposable
    {
        private const string Nome = "NexusAgente.Painel.v1";
        private const int Limite = 4096;
        private const PipeAccessRights DireitosCliente = PipeAccessRights.ReadData | PipeAccessRights.WriteData
            | PipeAccessRights.ReadPermissions | PipeAccessRights.Synchronize;
        private readonly object _acesso = new object();
        private NamedPipeServerStream _atual;
        private bool _encerrado;

        private sealed class Pedido
        {
            public string Operacao { get; set; }
            public string Valor { get; set; }
        }

        private sealed class Resposta
        {
            public bool Ok { get; set; }
            public StatusVinculo Status { get; set; }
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
                            var resposta = Processar(servidor, Ler<Pedido>(servidor, 1500));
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

        private static Resposta Processar(NamedPipeServerStream servidor, Pedido pedido)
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
                case "senha":
                    return new Resposta { Ok = (pedido.Valor ?? "").Length <= 128
                        && Comandos.ValidarSenhaFechamento(pedido.Valor) };
                case "termo":
                    return new Resposta { Ok = ConfirmarTermo(pedido.Valor, identidade) };
                default:
                    return new Resposta();
            }
        }

        private static bool ConfirmarTermo(string codigo, string identidade)
        {
            string[] partes = identidade.Split('\\');
            if (!Regex.IsMatch(codigo ?? "", @"^[A-Z2-9]{10}$") || partes.Length != 2
                || string.Equals(partes[0], Environment.MachineName, StringComparison.OrdinalIgnoreCase)
                || string.Equals(partes[0], "NT AUTHORITY", StringComparison.OrdinalIgnoreCase)) return false;

            var cfg = Configuracao.Carregar();
            string token = cfg == null ? null : cfg.Token();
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

        private static Resposta Chamar(string operacao, string valor, int tempo)
        {
            try
            {
                using (var cliente = new NamedPipeClientStream(".", Nome, DireitosCliente,
                    PipeOptions.Asynchronous, TokenImpersonationLevel.Identification, HandleInheritability.None))
                {
                    cliente.Connect(250);
                    var dono = cliente.GetAccessControl().GetOwner(typeof(SecurityIdentifier));
                    if (!DadosProtegidos.Sistema.Equals(dono)) return new Resposta();
                    Escrever(cliente, new Pedido { Operacao = operacao, Valor = valor });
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
            return Chamar("status", null, 400).Status ?? EstadoPainel.Ler()
                ?? new StatusVinculo { Erro = "A configuração do agente ainda não pôde ser consultada." };
        }

        internal static bool ValidarSenha(string senha) { return Chamar("senha", senha, 35000).Ok; }
        internal static bool EnviarTermo(string codigo) { return Chamar("termo", codigo, 35000).Ok; }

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
