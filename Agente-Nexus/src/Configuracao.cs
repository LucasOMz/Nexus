// =====================================================================
// Configuração do agente — servidor, vínculo e identidade
// =====================================================================
//
// ## O que fica em disco
//
// `%ProgramData%\Nexus\agente.json`
//
//   servidor   texto claro (não é segredo; é o endereço do Nexus)
//   ativo_id   texto claro
//   token      **cifrado com DPAPI de máquina** (base64)
//
// ## Por que DPAPI e não um arquivo qualquer
//
// Uma chave em texto pode ser copiada para outra máquina e funcionar. A
// protegida por DPAPI só é decifrável **naquela máquina** — copiar o arquivo
// não serve. É a diferença entre "segredo guardado" e "segredo guardado de
// verdade".
//
// O escopo é `LocalMachine`: o serviço roda como SYSTEM e a tarefa de logon
// como o usuário. Escopo de usuário faria o token sumir para um dos dois.
//
// =====================================================================

using System;
using System.Collections.Generic;
using System.IO;
using System.Security.Cryptography;
using System.Text;
using System.Web.Script.Serialization;

namespace AgenteNexus
{
    public class Configuracao
    {
        public string Servidor { get; set; }
        public int AtivoId { get; set; }
        // Token cifrado, em base64. Nunca em claro no arquivo.
        public string TokenProtegido { get; set; }

        // Código de instalação. Fica guardado **mesmo após o sucesso**, para
        // permitir recadastrar quando o ativo é excluído no painel.
        public string CodigoPendenteProtegido { get; set; }

        // De quantas em quantas horas enviar a lista de programas.
        //
        // Vem do servidor, na resposta do inventario. Guardado aqui para
        // sobreviver a reinicio e para o agente nao perder o valor quando o
        // servidor estiver fora do ar.
        public int IntervaloSoftwareHoras { get; set; }

        // De quantos em quantos minutos enviar o inventário de hardware.
        //
        // Também vem do servidor (Administração → Agente Nexus no Nexus). Zero
        // = o servidor nunca respondeu: o serviço usa 60 minutos.
        public int IntervaloInventarioMinutos { get; set; }

        /// <summary>Intervalo efetivo do inventário, em minutos (15 a 1440).</summary>
        public int MinutosEntreColetas()
        {
            int m = IntervaloInventarioMinutos;
            return m < 15 || m > 1440 ? 60 : m;
        }

        /// <summary>
        /// O último registro FALHOU e o serviço ainda vai tentar de novo.
        ///
        /// ## Por que separado de `TemPendencia`
        ///
        /// O código fica guardado sempre — sucesso ou falha — porque é ele que
        /// permite refazer o cadastro quando o ativo é excluído.
        ///
        /// `TemPendencia` respondia "existe código guardado". Depois dessa
        /// mudança, **toda** máquina passou a responder `true`, e a tela
        /// mostrava "aguardando vinculação" mesmo com o registro concluído.
        ///
        /// Este campo responde a pergunta certa: o registro está pendente?
        /// </summary>
        public bool RegistroPendente { get; set; }

        // ---------------------------------------------------------- agente 1.2
        // Identidade por chave do dispositivo (ver Identidade.cs). Nada aqui é
        // segredo: a chave privada fica no TPM ou no repositório do Windows.
        public int DispositivoId { get; set; }
        public string NomeChave { get; set; }
        public string ProtecaoChave { get; set; }          // tpm | windows
        public string EstadoDispositivo { get; set; }      // pendente | aprovado | recusado | suspenso | revogado
        public string MensagemDispositivo { get; set; }
        public string CodigoConferencia { get; set; }
        public string ImpressaoSid { get; set; }
        public string ImpressaoUuid { get; set; }
        public string ImpressaoSerial { get; set; }
        public string DominioMaquina { get; set; }
        // Quando o Nexus respondeu que não tem as rotas do 1.2 (servidor antigo).
        public string ServidorSemDispositivos { get; set; }

        private static readonly object AcessoConfig = new object();

        private static Configuracao LerArquivo(string caminho)
        {
            if ((File.GetAttributes(caminho) & FileAttributes.ReparsePoint) != 0)
                throw new UnauthorizedAccessException();
            using (var arquivo = new FileStream(caminho, FileMode.Open, FileAccess.Read, FileShare.Read | FileShare.Delete))
            using (var leitor = new StreamReader(arquivo, Encoding.UTF8))
            {
                var cfg = new JavaScriptSerializer().Deserialize<Configuracao>(leitor.ReadToEnd());
                if (cfg == null || string.IsNullOrWhiteSpace(cfg.Servidor))
                    throw new InvalidDataException();
                return cfg;
            }
        }

        public static Configuracao Carregar()
        {
            string erro;
            return Carregar(out erro);
        }

        internal static Configuracao Carregar(out string erro)
        {
            erro = null;
            lock (AcessoConfig)
            {
                try
                {
                    string protegido = DadosProtegidos.Arquivo();
                    string legado = Path.Combine(
                        Environment.GetFolderPath(Environment.SpecialFolder.CommonApplicationData), "Nexus", "agente.json");
                    if (Modo.Autonomo) return LerArquivo(protegido);
                    Configuracao cfg;
                    try { cfg = LerArquivo(protegido); }
                    catch (FileNotFoundException)
                    {
                        cfg = LerArquivo(legado);
                        DadosProtegidos.GravarAtomico(protegido, cfg);
                    }
                    if (File.Exists(legado)) File.Delete(legado);
                    return cfg;
                }
                catch (FileNotFoundException) { }
                catch (DirectoryNotFoundException) { }
                catch (UnauthorizedAccessException) { erro = "Acesso negado à configuração do agente."; }
                catch (InvalidDataException) { erro = "O arquivo de configuração do agente está inválido."; }
                catch (ArgumentException) { erro = "O arquivo de configuração do agente está inválido."; }
                catch (InvalidOperationException) { erro = "O arquivo de configuração do agente está inválido."; }
                catch (IOException) { erro = "Não foi possível ler ou migrar a configuração do agente."; }
                return null;
            }
        }

        public void Salvar()
        {
            lock (AcessoConfig)
            {
                DadosProtegidos.GravarAtomico(DadosProtegidos.Arquivo(), this);
                EstadoPainel.Publicar(this);
            }
        }


        /// <summary>Cifra um texto com DPAPI de máquina.</summary>
        public static string Cifrar(string texto)
        {
            if (string.IsNullOrEmpty(texto)) return null;
            byte[] cifrado = ProtectedData.Protect(
                Encoding.UTF8.GetBytes(texto), null, DataProtectionScope.LocalMachine);
            return Convert.ToBase64String(cifrado);
        }

        /// <summary>Decifra. Devolve null se o blob não abrir nesta máquina.</summary>
        public static string Decifrar(string base64)
        {
            if (string.IsNullOrEmpty(base64)) return null;
            try
            {
                byte[] claro = ProtectedData.Unprotect(
                    Convert.FromBase64String(base64), null, DataProtectionScope.LocalMachine);
                return Encoding.UTF8.GetString(claro);
            }
            catch (CryptographicException) { return null; }
            catch (FormatException) { return null; }
        }

        /// <summary>Guarda o código para tentar de novo depois.</summary>
        public void DefinirCodigoPendente(string codigo)
        {
            CodigoPendenteProtegido = Cifrar(codigo);
        }

        public string CodigoPendente()
        {
            return Decifrar(CodigoPendenteProtegido);
        }

        public bool TemPendencia
        {
            get { return !string.IsNullOrEmpty(CodigoPendenteProtegido); }
        }

        public void LimparPendencia()
        {
            CodigoPendenteProtegido = null;
        }

        /// <summary>Guarda o token cifrado com DPAPI de máquina.</summary>
        public void DefinirToken(string token)
        {
            byte[] claro = Encoding.UTF8.GetBytes(token);
            byte[] cifrado = ProtectedData.Protect(
                claro, null, DataProtectionScope.LocalMachine);
            TokenProtegido = Convert.ToBase64String(cifrado);
        }

        /// <summary>Recupera o token. Devolve null se o blob não abrir aqui.</summary>
        public string Token()
        {
            if (string.IsNullOrEmpty(TokenProtegido)) return null;
            try
            {
                byte[] cifrado = Convert.FromBase64String(TokenProtegido);
                byte[] claro = ProtectedData.Unprotect(
                    cifrado, null, DataProtectionScope.LocalMachine);
                return Encoding.UTF8.GetString(claro);
            }
            catch (CryptographicException)
            {
                // Blob de outra máquina ou de outro sistema. Reformatar o PC
                // chega aqui — e aí é preciso registrar de novo.
                return null;
            }
            catch (FormatException) { return null; }
        }

        /// <summary>URL completa de um endpoint, com barra normalizada.</summary>
        public string Url(string caminho)
        {
            string base_ = (Servidor ?? "").TrimEnd('/');
            return base_ + "/api/v1" + caminho;
        }
    }

    public static class Comandos
    {
        /// <summary>Prepara a primeira vinculação sem depender de rede durante a instalação.</summary>
        public static int PrepararVinculo(string servidor, string codigo)
        {
            string erro;
            var atual = Configuracao.Carregar(out erro);
            if (erro != null) return 1;
            if (atual != null && atual.AtivoId > 0 && !atual.RegistroPendente)
                return 0;

            Uri url;
            if (!Uri.TryCreate(servidor, UriKind.Absolute, out url)
                || (url.Scheme != Uri.UriSchemeHttp && url.Scheme != Uri.UriSchemeHttps)
                || !string.IsNullOrEmpty(url.UserInfo) || !string.IsNullOrEmpty(url.Query)
                || !string.IsNullOrEmpty(url.Fragment))
                return 2;

            try
            {
                var cfg = new Configuracao { Servidor = url.AbsoluteUri.TrimEnd('/'), RegistroPendente = true };
                if (!string.IsNullOrWhiteSpace(codigo)) cfg.DefinirCodigoPendente(codigo.Trim());
                cfg.Salvar();
                return 0;
            }
            catch (Exception)
            {
                Console.Error.WriteLine("Não foi possível preparar o vínculo do agente.");
                return 1;
            }
        }

        /// <summary>
        /// Conecta a máquina ao Nexus (agente 1.2): cria a chave do dispositivo
        /// e se inscreve. O código de instalação é opcional.
        ///
        /// Saída: 0 aprovada · 3 aguardando aprovação ou servidor fora do ar ·
        /// 1 recusada pelo servidor · 2 uso incorreto.
        /// </summary>
        public static int Registrar(string servidor, string codigo)
        {
            Uri url;
            if (string.IsNullOrEmpty(servidor) || !Uri.TryCreate(servidor, UriKind.Absolute, out url)
                || (url.Scheme != Uri.UriSchemeHttp && url.Scheme != Uri.UriSchemeHttps))
            {
                Console.Error.WriteLine(
                    "Uso: agente.exe registrar --servidor https://host:porta [--codigo AAAA-BBBB-CCCC]");
                return 2;
            }
            Vinculo.Conectar(url.AbsoluteUri.TrimEnd('/'), (codigo ?? "").Trim());
            bool recem;
            try
            {
                if (Vinculo.Garantir(out recem))
                {
                    var ok = Configuracao.Carregar();
                    Console.WriteLine("Máquina aprovada no Nexus. ativo_id=" + (ok == null ? 0 : ok.AtivoId));
                    return 0;
                }
            }
            catch (Exception ex)
            {
                EstadoLocal.Gravar(false, ex.Message);
                string m = ex.Message ?? "";
                if (m.IndexOf("codigo_obrigatorio", StringComparison.OrdinalIgnoreCase) >= 0
                    || m.IndexOf("assinatura_invalida", StringComparison.OrdinalIgnoreCase) >= 0
                    || m.IndexOf("chave_invalida", StringComparison.OrdinalIgnoreCase) >= 0)
                {
                    Console.Error.WriteLine("O Nexus recusou a inscrição: " + m);
                    return 1;
                }
                Console.WriteLine("Servidor indisponível agora (" + m + "). O agente tenta de novo sozinho.");
                return 3;
            }
            var cfg = Configuracao.Carregar();
            if (cfg != null && !string.IsNullOrEmpty(cfg.CodigoConferencia))
                Console.WriteLine("Aguardando aprovação no Nexus. Código de conferência: " + cfg.CodigoConferencia);
            return 3;
        }

        /// <summary>
        /// Registro do agente 1.1: troca o código de instalação por um token
        /// fixo. Usado só com um Nexus ainda sem as rotas do 1.2.
        /// </summary>
        public static int RegistrarLegado(string servidor, string codigo)
        {
            if (string.IsNullOrEmpty(servidor) || string.IsNullOrEmpty(codigo))
            {
                Console.Error.WriteLine(
                    "Uso: agente.exe registrar --servidor https://host:porta --codigo AAAA-BBBB-CCCC");
                return 2;
            }

            var atual = Configuracao.Carregar();
            var inv = Coletor.Inventario();
            var corpo = new Dictionary<string, object> {
                { "codigo", codigo },
                { "serial", inv["serial"] },
                { "hostname", inv["hostname"] },
                { "basico", inv["basico"] },
                { "detalhes", inv["detalhes"] },
            };

            var cfg = new Configuracao { Servidor = servidor, ServidorSemDispositivos = atual == null ? null : atual.ServidorSemDispositivos };
            string resposta;
            try
            {
                resposta = Canal.Post(cfg.Url("/agente/registrar"), Canal.Json(corpo), null);
            }
            catch (Exception ex)
            {
                if (atual != null && atual.AtivoId > 0 && !atual.RegistroPendente)
                {
                    Console.Error.WriteLine("A configuração atual foi preservada porque o novo vínculo falhou.");
                    return 1;
                }
                // ## Não falha: guarda o código e tenta de novo sozinho
                //
                // Antes o instalador abortava com "Falha no registro", fechava
                // a janela, e o técnico ficava sem nada — sem saber quando
                // tentar de novo.
                //
                // Agora o código fica guardado (com DPAPI) e o serviço tenta
                // a cada ciclo. Quando o servidor passar a conhecer a máquina,
                // ela se conecta sozinha, sem reinstalar nada.
                //
                // O código de saída 3 é distinto de 1 (erro real): o
                // instalador sabe que isto é "pendente", não "falhou".
                cfg.DefinirCodigoPendente(codigo);
                cfg.RegistroPendente = true;
                try
                {
                    cfg.Salvar();
                }
                catch (Exception erroGravacao)
                {
                    // %ProgramData% exige elevacao. Em producao o instalador ja
                    // roda como administrador; sem ele, avisar e melhor que um
                    // stack trace na cara do tecnico.
                    Console.Error.WriteLine(
                        "Nao foi possivel gravar a configuracao: " + erroGravacao.Message);
                    Console.Error.WriteLine(
                        "Execute o instalador como Administrador.");
                    return 1;
                }
                EstadoLocal.Gravar(false, ex.Message);
                Console.WriteLine("Registro pendente: " + ex.Message);
                Console.WriteLine(
                    "O agente vai tentar de novo automaticamente. Nada mais a fazer.");
                return 3;
            }

            var ser = new JavaScriptSerializer();
            var dados = ser.Deserialize<Dictionary<string, object>>(resposta);
            object token;
            if (dados == null || !dados.TryGetValue("token", out token) || token == null)
            {
                Console.Error.WriteLine("Resposta sem token: " + resposta);
                return 1;
            }

            cfg.AtivoId = Convert.ToInt32(dados["ativo_id"]);
            cfg.DefinirToken(Convert.ToString(token));

            // O código fica guardado MESMO no sucesso: é o que permite
            // recadastrar se o ativo for excluído depois. O token sozinho
            // não serve para isso — ele aponta para o ativo que sumiu.
            cfg.DefinirCodigoPendente(codigo);
            cfg.RegistroPendente = false;
            cfg.Salvar();

            Console.WriteLine("Registrado. ativo_id=" + cfg.AtivoId);
            Console.WriteLine("Servidor: " + cfg.Servidor);
            return 0;
        }

        /// <summary>Envia o inventário usando o token guardado.</summary>
        public static int Enviar()
        {
            var cfg = Configuracao.Carregar();
            if (cfg == null)
            {
                Console.Error.WriteLine("Agente não registrado. Rode 'registrar' primeiro.");
                return 2;
            }
            string token = Vinculo.Credencial(cfg);
            if (token == null)
            {
                Console.Error.WriteLine(cfg.DispositivoId > 0
                    ? "Máquina ainda não aprovada no Nexus (" + (cfg.EstadoDispositivo ?? "pendente") + ")."
                    : "Token não pôde ser aberto nesta máquina. Registre novamente.");
                return 2;
            }

            string corpo = Canal.Json(Coletor.Inventario());
            try
            {
                string r = Canal.Post(cfg.Url("/agente/inventario"), corpo, token);
                EstadoLocal.Gravar(true, r);
                Console.WriteLine("Enviado. " + r);

                // O envio manual tambem manda a lista de programas. Sem isto,
                // "Atualizar agora" deixaria o software esperando o ciclo
                // diario — justamente o que o usuario quis evitar ao clicar.
                EnviarSoftwareComAviso(cfg, token);

                return 0;
            }
            catch (Exception ex)
            {
                EstadoLocal.Gravar(false, ex.Message);
                Console.Error.WriteLine("Falha no envio: " + ex.Message);

                // O ativo foi excluído. O token continua válido, mas aponta
                // para algo que não existe mais — é preciso cadastrar do zero.
                if (ex.Message.IndexOf("ativo_removido", StringComparison.OrdinalIgnoreCase) >= 0)
                {
                    Console.WriteLine("Ativo removido. Cadastrando novamente...");
                    cfg.TokenProtegido = null;
                    cfg.AtivoId = 0;
                    cfg.Salvar();

                    if (TentarRegistroPendente())
                        return Enviar();
                }
                return 1;
            }
        }


        /// <summary>
        /// Se existe código pendente, tenta o registro antes de enviar.
        ///
        /// ## Por que isto existe
        ///
        /// Quando a instalação não consegue registrar — servidor fora do ar,
        /// ou a máquina ainda não conhecida — o código fica guardado com
        /// DPAPI. Aqui ele é usado em cada ciclo do serviço.
        ///
        /// Quando dá certo, o próprio `Registrar` grava o token e limpa a
        /// pendência. A máquina passa a enviar sem ninguém tocar em nada.
        /// </summary>
        public static bool TentarRegistroPendente()
        {
            var cfg = Configuracao.Carregar();
            if (cfg == null || (cfg.AtivoId > 0 && !cfg.RegistroPendente) || !cfg.TemPendencia) return false;

            string codigo = cfg.CodigoPendente();
            if (string.IsNullOrEmpty(codigo)) return false;

            return RegistrarLegado(cfg.Servidor, codigo) == 0;
        }

        /// <summary>Resultado de pedir ao Nexus para autorizar uma troca de vínculo.</summary>
        internal enum Autorizacao { Liberada, SenhaIncorreta, SemSenhaDefinida, ServidorIndisponivel }

        /// <summary>
        /// Autoriza trocar o vínculo de uma máquina **já vinculada**.
        ///
        /// Exige a senha do agente definida no Nexus e validada por ele com o
        /// token desta máquina. Sem senha definida, recusa: liberar a troca
        /// para qualquer usuário da estação permitiria apontar o inventário
        /// para outro servidor. Falha de rede também recusa — uma trava que
        /// abre quando a rede cai não é trava.
        /// </summary>
        internal static Autorizacao AutorizarTroca(Configuracao cfg, string senha)
        {
            string token;
            try { token = Vinculo.Credencial(cfg); }
            catch (Exception) { return Autorizacao.ServidorIndisponivel; }
            if (token == null) return Autorizacao.Liberada;
            string resposta;
            try
            {
                var corpo = new Dictionary<string, object> { { "senha", senha ?? "" } };
                resposta = Canal.Post(cfg.Url("/agente/validar-senha"), Canal.Json(corpo), token);
            }
            catch (Exception ex)
            {
                return ex.Message.IndexOf("senha_incorreta", StringComparison.OrdinalIgnoreCase) >= 0
                    ? Autorizacao.SenhaIncorreta : Autorizacao.ServidorIndisponivel;
            }
            // Servidor antigo não informa `senha_definida`: tratado como
            // "sem senha", o lado seguro.
            return (resposta ?? "").Replace(" ", "").IndexOf("\"senha_definida\":true", StringComparison.Ordinal) >= 0
                ? Autorizacao.Liberada : Autorizacao.SemSenhaDefinida;
        }

        /// <summary>
        /// Envio feito pelo serviço — sem console, sem estourar exceção.
        ///
        /// O serviço roda sem ninguém olhando: uma exceção aqui mataria a
        /// thread do laço e o agente pararia em silêncio. Quem chama trata, e
        /// o erro vai para o log do serviço.
        /// </summary>
        public static void EnviarSilencioso()
        {
            var cfg = Configuracao.Carregar();
            if (cfg == null) throw new InvalidOperationException("nao registrado");
            string token = Vinculo.Credencial(cfg);
            if (token == null)
                throw new InvalidOperationException(cfg.DispositivoId > 0
                    ? "Máquina aguardando aprovação no Nexus." : "token ilegivel");

            // Os usuários vêm das sessões do Windows, não da sessão do
            // processo — o serviço não tem uma.
            string corpo = Canal.Json(Coletor.Inventario(Sessoes.UsuariosAtivos()));
            string resposta;
            try
            {
                resposta = Canal.Post(cfg.Url("/agente/inventario"), corpo, token);
            }
            catch (Exception ex)
            {
                // Sessão vencida ou cortada no Nexus: a próxima tentativa pede outra.
                if (ex.Message.IndexOf("token_invalido", StringComparison.OrdinalIgnoreCase) >= 0)
                    Vinculo.InvalidarSessao();
                if (cfg.DispositivoId <= 0 && cfg.TemPendencia && ex.Message.IndexOf("ativo_removido", StringComparison.OrdinalIgnoreCase) >= 0)
                {
                    cfg.RegistroPendente = true;
                    cfg.TokenProtegido = null;
                    cfg.AtivoId = 0;
                    cfg.Salvar();
                }
                throw;
            }
            EstadoLocal.Gravar(true, "ok");

            // O servidor manda de quanto em quanto tempo enviar o software.
            // Guardar aqui permite mudar o intervalo pelo painel, sem
            // reinstalar o agente.
            int horas = ExtrairInteiro(resposta, "intervalo_software_horas", 1, 168);
            int minutos = ExtrairInteiro(resposta, "intervalo_inventario_minutos", 15, 1440);
            bool mudou = false;
            if (horas > 0 && horas != cfg.IntervaloSoftwareHoras) { cfg.IntervaloSoftwareHoras = horas; mudou = true; }
            if (minutos > 0 && minutos != cfg.IntervaloInventarioMinutos) { cfg.IntervaloInventarioMinutos = minutos; mudou = true; }
            if (mudou) cfg.Salvar();
        }



        /// <summary>
        /// Lê um inteiro de primeiro nível de uma resposta JSON do servidor.
        ///
        /// Implementado à mão porque o alvo é .NET Framework 4.0 com C# 5:
        /// não há `System.Text.Json`, e o `JavaScriptSerializer` traria uma
        /// dependência de assembly só para ler um inteiro.
        ///
        /// Devolve 0 quando não encontra — o chamador decide o padrão.
        /// </summary>
        internal static int ExtrairInteiro(string json, string nome, int minimo, int maximo)
        {
            if (string.IsNullOrEmpty(json)) return 0;

            string chave = "\"" + nome + "\"";
            int pos = json.IndexOf(chave, StringComparison.Ordinal);
            if (pos < 0) return 0;

            int doisPontos = json.IndexOf(':', pos + chave.Length);
            if (doisPontos < 0) return 0;

            int inicio = doisPontos + 1;
            while (inicio < json.Length && char.IsWhiteSpace(json[inicio])) inicio++;

            int fim = inicio;
            while (fim < json.Length && char.IsDigit(json[fim])) fim++;
            if (fim == inicio) return 0;

            int valor;
            if (!int.TryParse(json.Substring(inicio, fim - inicio), out valor))
                return 0;

            // Fora da faixa sã é resposta corrompida: vale mais o padrão que
            // um intervalo de 10 anos.
            return valor < minimo || valor > maximo ? 0 : valor;
        }

        /// <summary>
        /// Envia a lista de programas instalados.
        ///
        /// ## Frequência: uma vez por hora
        ///
        /// Software muda mais que hardware — instalação e desinstalação
        /// acontecem no meio do dia, e uma lista de 24h atrás esconde a
        /// mudança que o técnico acabou de fazer.
        ///
        /// O controle fica em `software.json`: se a última coleta tem menos
        /// de uma hora, não envia. O envio manual ("Atualizar agora") também
        /// marca, para não haver dois envios seguidos.
        /// </summary>
        public static int EnviarSoftware()
        {
            var cfg = Configuracao.Carregar();
            if (cfg == null || cfg.AtivoId == 0)
            {
                Console.Error.WriteLine("Agente nao registrado.");
                return 2;
            }

            string token = Vinculo.Credencial(cfg);
            if (token == null)
            {
                Console.Error.WriteLine("Sem vínculo ativo com o Nexus.");
                return 2;
            }

            var lista = ColetorSoftware.Coletar();
            var corpo = new Dictionary<string, object> { { "software", lista } };

            string resposta = Canal.Post(
                cfg.Url("/agente/software"), Canal.Json(corpo), token);

            Console.WriteLine("Enviados " + lista.Count + " programas.");
            if (!string.IsNullOrEmpty(resposta))
                Console.WriteLine(resposta);

            EstadoLocal.Gravar(true, "software");
            return 0;
        }

        /// <summary>
        /// Envia a lista de programas mostrando o resultado, sem derrubar o
        /// envio principal.
        ///
        /// Usado pelo envio manual, onde a pessoa está olhando a tela e quer
        /// saber o que aconteceu — diferente do ciclo do serviço, que só
        /// registra em log.
        /// </summary>
        public static void EnviarSoftwareComAviso(Configuracao cfg, string token)
        {
            try
            {
                var lista = ColetorSoftware.Coletar();
                var corpo = new Dictionary<string, object> { { "software", lista } };

                string resposta = Canal.Post(
                    cfg.Url("/agente/software"), Canal.Json(corpo), token);

                MarcarSoftware(cfg);
                Console.WriteLine(
                    "Softwares: " + lista.Count + " enviados. " + resposta);
            }
            catch (Exception ex)
            {
                // Não propaga: o inventário já foi aceito. Avisar é o bastante.
                Console.WriteLine("Softwares: falhou (" + ex.Message + ")");
            }
        }

        /// <summary>
        /// Versao silenciosa, chamada pelo servico a cada ciclo.
        ///
        /// **Nao lanca**: o servico nao pode morrer porque a coleta de
        /// software falhou. Devolve `true` quando enviou.
        /// </summary>
        public static bool EnviarSoftwareSeVencido(int horas)
        {
            try
            {
                var cfg = Configuracao.Carregar();
                if (cfg == null || cfg.AtivoId == 0) return false;

                if (!SoftwareVencido(cfg, horas)) return false;
                string token = Vinculo.Credencial(cfg);
                if (token == null) return false;

                var lista = ColetorSoftware.Coletar();
                var corpo = new Dictionary<string, object> { { "software", lista } };

                Canal.Post(cfg.Url("/agente/software"), Canal.Json(corpo), token);
                MarcarSoftware(cfg);
                return true;
            }
            catch (Exception ex)
            {
                ServicoAgente.Registrar("software nao enviado: " + ex.Message);
                return false;
            }
        }

        /// <summary>Ja passou tempo suficiente desde o ultimo envio?</summary>
        private static bool SoftwareVencido(Configuracao cfg, int horas)
        {
            try
            {
                string caminho = System.IO.Path.Combine(
                    Operacao.PastaDados(), "software.json");

                if (!System.IO.File.Exists(caminho)) return true;

                string texto = System.IO.File.ReadAllText(caminho);
                DateTime quando;
                if (!DateTime.TryParse(texto, out quando)) return true;

                return (DateTime.UtcNow - quando).TotalHours >= horas;
            }
            catch (Exception) { return true; }
        }

        private static void MarcarSoftware(Configuracao cfg)
        {
            try
            {
                System.IO.File.WriteAllText(
                    System.IO.Path.Combine(Operacao.PastaDados(), "software.json"),
                    DateTime.UtcNow.ToString("o"));
            }
            catch (Exception) { }
        }

        /// <summary>Mostra o inventário sem enviar — para diagnóstico.</summary>
        public static int Coletar()
        {
            // winexe sem console lanca IOException aqui. O
            // ConsoleSobDemanda ja ajustou a saida quando havia console;
            // esta linha e so um reforco, e nao pode derrubar o comando.
            try { Console.OutputEncoding = Encoding.UTF8; } catch (Exception) { }
            Console.WriteLine(Canal.Json(Coletor.Inventario()));
            return 0;
        }
    }
}
