// =====================================================================
// Identidade do dispositivo (agente 1.2)
// =====================================================================
//
// ## A chave é a identidade
//
// Na primeira conexão o agente cria um par de chaves ECDSA P-256:
//
//   1. no TPM ("Microsoft Platform Crypto Provider"), quando a máquina tem
//      TPM 2.0 — a chave privada nunca sai do chip;
//   2. senão, no repositório de chaves de máquina do Windows (CNG), sem
//      permissão de exportação. Funciona em qualquer máquina, com ou sem TPM.
//
// O Nexus guarda só a chave pública. A cada hora o serviço pede um desafio,
// assina com a chave e recebe uma credencial de 1 hora. Nada de segredo fixo
// gravado em disco: o antigo "token" do agente 1.1 deixa de existir assim
// que a máquina migra.
//
// ## Imagem (WDS / sysprep)
//
// Junto da chave ficam três marcas da máquina: SID da máquina (muda com o
// sysprep /generalize), UUID da placa e serial. Se a configuração aparecer
// numa máquina com marcas diferentes, é uma cópia herdada da imagem: o
// agente descarta a identidade, cria uma chave nova e se inscreve de novo.
// Não há comando a rodar antes de capturar a imagem.
//
// ## Onde fica cada coisa
//
//   chave privada   TPM ou %ProgramData%\Microsoft\Crypto\Keys (só SYSTEM
//                   e Administradores; não exportável)
//   configuração    %ProgramData%\NexusAgente.Dados\agente.json (ACL só
//                   SYSTEM e Administradores) — sem segredo nenhum
//
// =====================================================================

using System;
using System.Collections.Generic;
using System.Globalization;
using System.Management;
using System.Security.Cryptography;
using System.Text;
using System.Web.Script.Serialization;

namespace AgenteNexus
{
    /// <summary>Par de chaves do dispositivo no CNG (TPM quando houver).</summary>
    internal static class ChaveDispositivo
    {
        private const string ProvedorTpm = "Microsoft Platform Crypto Provider";

        private static CngProvider Provedor(string protecao)
        {
            return protecao == "tpm" ? new CngProvider(ProvedorTpm) : CngProvider.MicrosoftSoftwareKeyStorageProvider;
        }

        private static CngKeyOpenOptions OpcoesAbrir()
        {
            return Modo.Autonomo ? CngKeyOpenOptions.None : CngKeyOpenOptions.MachineKey;
        }

        /// <summary>Abre a chave guardada na configuração, ou null.</summary>
        internal static CngKey Abrir(Configuracao cfg)
        {
            if (cfg == null || string.IsNullOrEmpty(cfg.NomeChave)) return null;
            try
            {
                if (!CngKey.Exists(cfg.NomeChave, Provedor(cfg.ProtecaoChave), OpcoesAbrir())) return null;
                return CngKey.Open(cfg.NomeChave, Provedor(cfg.ProtecaoChave), OpcoesAbrir());
            }
            catch (CryptographicException) { return null; }
        }

        /// <summary>Cria uma chave nova: TPM primeiro, depois o repositório do Windows.</summary>
        internal static CngKey Criar(Configuracao cfg)
        {
            string nome = "NexusAgente-" + Guid.NewGuid().ToString("N");
            foreach (string protecao in new[] { "tpm", "windows" })
            {
                // Modo de teste roda como usuário comum: chave do usuário, sem TPM
                // (o provedor do TPM costuma pedir elevação para chave de máquina).
                if (Modo.Autonomo && protecao == "tpm") continue;
                try
                {
                    var parametros = new CngKeyCreationParameters
                    {
                        Provider = Provedor(protecao),
                        ExportPolicy = CngExportPolicies.None,
                        KeyUsage = CngKeyUsages.Signing,
                        KeyCreationOptions = Modo.Autonomo ? CngKeyCreationOptions.None : CngKeyCreationOptions.MachineKey,
                    };
                    var chave = CngKey.Create(CngAlgorithm.ECDsaP256, nome, parametros);
                    cfg.NomeChave = nome;
                    cfg.ProtecaoChave = protecao;
                    return chave;
                }
                catch (CryptographicException ex)
                {
                    if (protecao == "tpm")
                        ServicoAgente.Registrar("TPM indisponível para a chave (" + ex.Message.Trim() + "); usando o repositório do Windows.");
                    else throw;
                }
                catch (PlatformNotSupportedException)
                {
                    if (protecao != "tpm") throw;
                }
            }
            throw new CryptographicException("Não foi possível criar a chave do dispositivo.");
        }

        internal static void Apagar(Configuracao cfg)
        {
            using (var chave = Abrir(cfg))
            {
                if (chave == null) return;
                try { chave.Delete(); } catch (CryptographicException) { }
            }
        }

        private static string B64(byte[] dados, int inicio, int tamanho)
        {
            return Convert.ToBase64String(dados, inicio, tamanho).TrimEnd('=').Replace('+', '-').Replace('/', '_');
        }

        /// <summary>"P256:&lt;x&gt;.&lt;y&gt;" em base64url.</summary>
        internal static string Publica(CngKey chave)
        {
            // BCRYPT_ECCKEY_BLOB: magia (4) + tamanho (4) + X (32) + Y (32).
            byte[] blob = chave.Export(CngKeyBlobFormat.EccPublicBlob);
            if (blob.Length != 72) throw new CryptographicException("Chave pública inesperada.");
            return "P256:" + B64(blob, 8, 32) + "." + B64(blob, 40, 32);
        }

        /// <summary>Assinatura ECDSA/SHA-256 (r||s, 64 bytes) em base64url.</summary>
        internal static string Assinar(CngKey chave, string texto)
        {
            using (var ecdsa = new ECDsaCng(chave))
            {
                ecdsa.HashAlgorithm = CngAlgorithm.Sha256;
                byte[] assinatura = ecdsa.SignData(Encoding.UTF8.GetBytes(texto));
                return B64(assinatura, 0, assinatura.Length);
            }
        }
    }

    /// <summary>Marcas que distinguem esta máquina de uma cópia da mesma imagem.</summary>
    internal sealed class Impressao
    {
        public string Sid;
        public string Uuid;
        public string Serial;
        public string Dominio;
        public bool NoDominio;

        private static string Wmi(string consulta, string campo)
        {
            try
            {
                using (var busca = new ManagementObjectSearcher("root\\cimv2", consulta))
                    foreach (ManagementObject obj in busca.Get())
                    {
                        object v = obj[campo];
                        if (v == null) continue;
                        string s = Convert.ToString(v, CultureInfo.InvariantCulture).Trim();
                        if (s.Length > 0) return s;
                    }
            }
            catch (ManagementException) { }
            catch (UnauthorizedAccessException) { }
            catch (System.Runtime.InteropServices.COMException) { }
            return null;
        }

        internal static Impressao Atual()
        {
            var i = new Impressao();
            // SID da máquina = SID do Administrador local (RID 500) sem o RID.
            string admin = Wmi("SELECT SID FROM Win32_UserAccount WHERE LocalAccount=True AND SID LIKE 'S-1-5-21-%-500'", "SID");
            if (!string.IsNullOrEmpty(admin) && admin.EndsWith("-500", StringComparison.Ordinal))
                i.Sid = admin.Substring(0, admin.Length - 4);
            i.Uuid = Wmi("SELECT UUID FROM Win32_ComputerSystemProduct", "UUID");
            i.Serial = Coletor.Serial();
            i.NoDominio = string.Equals(Wmi("SELECT PartOfDomain FROM Win32_ComputerSystem", "PartOfDomain"), "True", StringComparison.OrdinalIgnoreCase);
            i.Dominio = Wmi("SELECT Domain FROM Win32_ComputerSystem", "Domain");
            return i;
        }

        private static bool UuidValido(string uuid)
        {
            if (string.IsNullOrEmpty(uuid)) return false;
            string limpo = uuid.Replace("-", "").ToUpperInvariant();
            return limpo.Length >= 16 && limpo.Trim('0').Length > 0 && limpo.Trim('F').Length > 0;
        }

        /// <summary>A configuração foi gravada em OUTRA máquina (imagem, clone)?</summary>
        internal bool DifereDe(Configuracao cfg)
        {
            if (!string.IsNullOrEmpty(cfg.ImpressaoSid) && !string.IsNullOrEmpty(Sid)
                && !string.Equals(cfg.ImpressaoSid, Sid, StringComparison.OrdinalIgnoreCase)) return true;
            if (UuidValido(cfg.ImpressaoUuid) && UuidValido(Uuid)
                && !string.Equals(cfg.ImpressaoUuid, Uuid, StringComparison.OrdinalIgnoreCase)) return true;
            return false;
        }

        internal void Gravar(Configuracao cfg)
        {
            cfg.ImpressaoSid = Sid;
            cfg.ImpressaoUuid = Uuid;
            cfg.ImpressaoSerial = Serial;
            cfg.DominioMaquina = NoDominio ? Dominio : null;
        }
    }

    /// <summary>Inscrição, situação na fila e credencial curta.</summary>
    internal static class Vinculo
    {
        private static readonly object Trava = new object();
        private static string _sessao;
        private static int _sessaoDispositivo;
        private static DateTime _sessaoExpira;

        internal static string Versao()
        {
            try
            {
                var v = new Version(System.Diagnostics.FileVersionInfo.GetVersionInfo(typeof(Vinculo).Assembly.Location).FileVersion);
                return v.ToString(3);
            }
            catch (Exception) { return "1.2.0"; }
        }

        private static Dictionary<string, object> Ler(string json)
        {
            try { return new JavaScriptSerializer().Deserialize<Dictionary<string, object>>(json ?? ""); }
            catch (Exception) { return null; }
        }

        private static string Texto(Dictionary<string, object> d, string chave)
        {
            object v;
            return d != null && d.TryGetValue(chave, out v) && v != null ? Convert.ToString(v, CultureInfo.InvariantCulture) : null;
        }

        private static int Inteiro(Dictionary<string, object> d, string chave)
        {
            int n;
            return int.TryParse(Texto(d, chave), NumberStyles.Integer, CultureInfo.InvariantCulture, out n) ? n : 0;
        }

        /// <summary>Servidor sem as rotas do 1.2 (Nexus ainda não atualizado)?</summary>
        internal static bool RotaInexistente(Exception ex)
        {
            string m = ex.Message ?? "";
            return m.IndexOf("Not Found", StringComparison.OrdinalIgnoreCase) >= 0
                || m.IndexOf("Method Not Allowed", StringComparison.OrdinalIgnoreCase) >= 0;
        }

        internal static void InvalidarSessao()
        {
            lock (Trava) { _sessao = null; _sessaoDispositivo = 0; }
        }

        /// <summary>Esquece a identidade (clone, troca de servidor, dispositivo desconhecido).</summary>
        internal static void Descartar(Configuracao cfg, bool apagarChave)
        {
            if (apagarChave) ChaveDispositivo.Apagar(cfg);
            cfg.NomeChave = null;
            cfg.ProtecaoChave = null;
            cfg.DispositivoId = 0;
            cfg.EstadoDispositivo = null;
            cfg.MensagemDispositivo = null;
            cfg.CodigoConferencia = null;
            cfg.AtivoId = 0;
            cfg.RegistroPendente = true;
            InvalidarSessao();
        }

        /// <returns>true quando o estado mudou para aprovado agora.</returns>
        private static bool Aplicar(Configuracao cfg, Dictionary<string, object> d)
        {
            string anterior = cfg.EstadoDispositivo;
            int id = Inteiro(d, "dispositivo_id");
            if (id > 0) cfg.DispositivoId = id;
            string estado = Texto(d, "estado");
            if (!string.IsNullOrEmpty(estado)) cfg.EstadoDispositivo = estado;
            cfg.MensagemDispositivo = Texto(d, "mensagem");
            string conferencia = Texto(d, "codigo_conferencia");
            if (!string.IsNullOrEmpty(conferencia)) cfg.CodigoConferencia = conferencia;
            bool aprovado = cfg.EstadoDispositivo == "aprovado";
            int ativo = Inteiro(d, "ativo_id");
            if (aprovado && ativo > 0) cfg.AtivoId = ativo;
            cfg.RegistroPendente = !aprovado;
            if (aprovado)
            {
                // O token fixo do 1.1, se havia, foi migrado e não vale mais.
                cfg.TokenProtegido = null;
            }
            else InvalidarSessao();
            return aprovado && anterior != "aprovado";
        }

        private static void Inscrever(Configuracao cfg, Impressao imp)
        {
            var chave = ChaveDispositivo.Abrir(cfg);
            if (chave == null)
            {
                chave = ChaveDispositivo.Criar(cfg);
                imp.Gravar(cfg);
                // Grava o nome da chave antes de falar com o servidor: se a rede
                // cair no meio, a próxima tentativa usa a mesma chave.
                cfg.Salvar();
            }
            using (chave)
            {
                var inv = Coletor.Inventario(Sessoes.UsuariosAtivos());
                string publica = ChaveDispositivo.Publica(chave);
                string hostname = Convert.ToString(inv["hostname"]);
                string serial = Convert.ToString(inv["serial"]);
                var corpo = new Dictionary<string, object>
                {
                    { "chave", publica },
                    { "assinatura", ChaveDispositivo.Assinar(chave, "nexus.inscricao.v1\n" + publica + "\n" + hostname + "\n" + serial) },
                    { "protecao", cfg.ProtecaoChave },
                    { "sistema", "windows" },
                    { "versao", Versao() },
                    { "hostname", hostname },
                    { "dominio", imp.NoDominio ? imp.Dominio : "WORKGROUP" },
                    { "no_dominio", imp.NoDominio },
                    { "serial", serial },
                    { "uuid", imp.Uuid },
                    { "sid", imp.Sid },
                    { "codigo", cfg.CodigoPendente() },
                    { "basico", inv["basico"] },
                    { "detalhes", inv["detalhes"] },
                };
                // O token do 1.1, quando existe, prova que esta máquina já era
                // vinculada: o Nexus migra o vínculo sem passar pela fila.
                string resposta = Canal.Post(cfg.Url("/agente/dispositivos"), Canal.Json(corpo), cfg.Token());
                Aplicar(cfg, Ler(resposta));
                cfg.Salvar();
                ServicoAgente.Registrar("Inscrição enviada ao Nexus: " + cfg.EstadoDispositivo
                    + " (conferência " + cfg.CodigoConferencia + ", chave " + cfg.ProtecaoChave + ")");
            }
        }

        /// <summary>Consulta a situação; se aprovado, já abre a sessão.</summary>
        private static bool Consultar(Configuracao cfg)
        {
            string resposta;
            try
            {
                resposta = Canal.Post(cfg.Url("/agente/dispositivos/desafio"),
                    Canal.Json(new Dictionary<string, object> { { "dispositivo_id", cfg.DispositivoId } }), null);
            }
            catch (Exception ex)
            {
                if ((ex.Message ?? "").IndexOf("dispositivo_desconhecido", StringComparison.OrdinalIgnoreCase) >= 0)
                {
                    ServicoAgente.Registrar("O Nexus não conhece mais esta identidade: nova inscrição.");
                    Descartar(cfg, true);
                    cfg.Salvar();
                }
                throw;
            }
            var d = Ler(resposta);
            bool recem = Aplicar(cfg, d);
            cfg.Salvar();
            string desafio = Texto(d, "desafio");
            if (cfg.EstadoDispositivo == "aprovado" && !string.IsNullOrEmpty(desafio))
                AbrirSessao(cfg, desafio);
            if (recem) ServicoAgente.Registrar("Máquina aprovada no Nexus. Iniciando a coleta.");
            return recem;
        }

        private static void AbrirSessao(Configuracao cfg, string desafio)
        {
            using (var chave = ChaveDispositivo.Abrir(cfg))
            {
                if (chave == null) throw new InvalidOperationException("A chave do dispositivo não foi encontrada.");
                var corpo = new Dictionary<string, object>
                {
                    { "dispositivo_id", cfg.DispositivoId },
                    { "desafio", desafio },
                    { "assinatura", ChaveDispositivo.Assinar(chave, "nexus.sessao.v1\n" + cfg.DispositivoId + "\n" + desafio) },
                };
                var d = Ler(Canal.Post(cfg.Url("/agente/dispositivos/sessao"), Canal.Json(corpo), null));
                string token = Texto(d, "token");
                int validade = Inteiro(d, "validade_segundos");
                if (string.IsNullOrEmpty(token)) throw new InvalidOperationException("O Nexus não abriu a sessão.");
                _sessao = token;
                _sessaoDispositivo = cfg.DispositivoId;
                // Renova 5 minutos antes de vencer.
                _sessaoExpira = DateTime.UtcNow.AddSeconds(Math.Max(60, (validade > 0 ? validade : 3600) - 300));
            }
        }

        /// <summary>
        /// Deixa a máquina pronta para enviar: confere clone, inscreve e
        /// acompanha a fila. Devolve true quando está aprovada.
        /// </summary>
        internal static bool Garantir(out bool recemAprovado)
        {
            recemAprovado = false;
            lock (Trava)
            {
                var cfg = Configuracao.Carregar();
                if (cfg == null || string.IsNullOrEmpty(cfg.Servidor)) return false;

                var imp = Impressao.Atual();
                if ((cfg.DispositivoId > 0 || !string.IsNullOrEmpty(cfg.NomeChave)) && imp.DifereDe(cfg))
                {
                    ServicoAgente.Registrar("Configuração herdada de outra máquina (imagem ou clone). Criando uma identidade nova.");
                    // A chave da imagem não é apagada: ela pode estar em uso na
                    // máquina original, se a imagem foi capturada sem sysprep.
                    Descartar(cfg, false);
                    cfg.TokenProtegido = null;
                    cfg.ImpressaoSid = cfg.ImpressaoUuid = cfg.ImpressaoSerial = null;
                    cfg.Salvar();
                }

                // Nexus anterior ao 1.2: sem rota de inscrição, segue o caminho antigo.
                DateTime semRota;
                if (!string.IsNullOrEmpty(cfg.ServidorSemDispositivos)
                    && DateTime.TryParse(cfg.ServidorSemDispositivos, CultureInfo.InvariantCulture, DateTimeStyles.RoundtripKind, out semRota)
                    && DateTime.UtcNow - semRota < TimeSpan.FromHours(6))
                    return Legado(cfg);

                try
                {
                    if (cfg.DispositivoId <= 0)
                    {
                        Inscrever(cfg, imp);
                        recemAprovado = cfg.EstadoDispositivo == "aprovado";
                    }
                    else if (cfg.EstadoDispositivo != "aprovado" || cfg.AtivoId <= 0)
                    {
                        recemAprovado = Consultar(cfg);
                    }
                    else if (!string.Equals(cfg.DominioMaquina ?? "", imp.NoDominio ? imp.Dominio ?? "" : "", StringComparison.OrdinalIgnoreCase))
                    {
                        imp.Gravar(cfg);
                        cfg.Salvar();
                    }
                }
                catch (Exception ex)
                {
                    if (!RotaInexistente(ex)) throw;
                    cfg.ServidorSemDispositivos = DateTime.UtcNow.ToString("o", CultureInfo.InvariantCulture);
                    cfg.Salvar();
                    return Legado(cfg);
                }
                return cfg.EstadoDispositivo == "aprovado" && cfg.AtivoId > 0;
            }
        }

        private static bool Legado(Configuracao cfg)
        {
            if ((cfg.RegistroPendente || cfg.AtivoId <= 0) && cfg.Token() == null)
                return Comandos.TentarRegistroPendente();
            return cfg.AtivoId > 0 && cfg.Token() != null;
        }

        /// <summary>
        /// Credencial para as chamadas ao Nexus: a sessão de 1 hora (1.2) ou o
        /// token fixo enquanto a máquina ainda não migrou. Null = sem vínculo.
        /// </summary>
        internal static string Credencial(Configuracao cfg)
        {
            if (cfg == null) return null;
            if (cfg.DispositivoId <= 0) return cfg.Token();
            lock (Trava)
            {
                if (_sessao != null && _sessaoDispositivo == cfg.DispositivoId && DateTime.UtcNow < _sessaoExpira)
                    return _sessao;
                _sessao = null;
                var atual = Configuracao.Carregar() ?? cfg;
                Consultar(atual);
                return _sessao;
            }
        }

        /// <summary>
        /// Conecta a um servidor pela janela ou pela linha de comando.
        /// O código de instalação é opcional no 1.2.
        /// </summary>
        internal static Configuracao Conectar(string servidor, string codigo)
        {
            lock (Trava)
            {
                var atual = Configuracao.Carregar();
                bool mesmoServidor = atual != null && string.Equals((atual.Servidor ?? "").TrimEnd('/'), servidor.TrimEnd('/'), StringComparison.OrdinalIgnoreCase);
                Configuracao cfg;
                if (mesmoServidor)
                {
                    cfg = atual;
                    // Recusada ou revogada: uma nova conexão pela TI recomeça a
                    // inscrição com chave nova (volta para a fila).
                    if (cfg.EstadoDispositivo == "recusado" || cfg.EstadoDispositivo == "revogado")
                        Descartar(cfg, true);
                }
                else
                {
                    if (atual != null) ChaveDispositivo.Apagar(atual);
                    cfg = new Configuracao { Servidor = servidor.TrimEnd('/'), RegistroPendente = true };
                    InvalidarSessao();
                }
                cfg.ServidorSemDispositivos = null;
                if (!string.IsNullOrEmpty(codigo)) cfg.DefinirCodigoPendente(codigo);
                cfg.Salvar();
                return cfg;
            }
        }
    }
}
