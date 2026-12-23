// =====================================================================
// Agente Nexus — coletor de inventário
// =====================================================================
//
// Compilado com o csc.exe do .NET Framework 4.0 (C# 5): sem interpolação
// de string, sem membros de expressão. É o compilador que já existe em
// qualquer Windows 10, sem SDK instalado.
//
// ## Modos
//
//   --servico   serviço do Windows (NexusAgente, LocalSystem): coleta e envia
//   (nenhum)    ícone na bandeja + janela única de status e conexão
//   coletar     lê o hardware e imprime o JSON (não precisa de servidor)
//   registrar   troca o código de instalação pelo token da máquina
//   enviar      envia o inventário com o token guardado
//
// ## O que ele coleta
//
// Fabricante, modelo, serial, CPU, memória, discos, rede, monitores, BIOS,
// placa, GPU, sistema, tempo ligado, último usuário a fazer logon e a lista
// de programas instalados (nome, versão, editor). Tudo via WMI e registro.
//
// ## O que ele NÃO faz
//
// - Não abre porta de escuta na rede (o canal com a bandeja é um named pipe
//   local, restrito a SYSTEM e a usuários interativos).
// - Não executa comandos arbitrários vindos do servidor. Ele consulta uma
//   lista FECHADA de ações (coletar agora, testar comunicação, status do
//   serviço); qualquer outro tipo é ignorado.
// - Não lê documentos, navegador, e-mail, teclado ou tela do usuário.
// - Não injeta código em outros processos, não manipula tokens e não usa
//   PowerShell nem scripts em tempo de execução.
//
// =====================================================================

using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Management;
using System.Net;
using System.Security.Cryptography;
using System.Text;
using System.Web.Script.Serialization;

// Metadados completos: é o que o Windows mostra em Propriedades → Detalhes e o
// que o Defender e o SmartScreen leem ao avaliar um binário desconhecido. Um
// executável sem empresa, descrição e versão parece descartável — e é tratado
// como tal.
[assembly: System.Reflection.AssemblyTitle("Agente Nexus")]
[assembly: System.Reflection.AssemblyDescription("Agente de inventário de TI do Nexus: coleta hardware e software instalados e envia ao servidor Nexus da empresa.")]
[assembly: System.Reflection.AssemblyCompany("Nexus")]
[assembly: System.Reflection.AssemblyProduct("Agente Nexus")]
[assembly: System.Reflection.AssemblyCopyright("Nexus")]
[assembly: System.Reflection.AssemblyVersion("1.0.0.0")]
[assembly: System.Reflection.AssemblyFileVersion("1.2.0.0")]
[assembly: System.Runtime.InteropServices.ComVisible(false)]

namespace AgenteNexus
{
    /// <summary>Coleta de hardware via WMI.</summary>
    public static class Coletor
    {
        private const string NS = "root\\cimv2";
        private const string NS_WMI = "root\\wmi";

        /// <summary>Primeiro valor de uma consulta WMI, ou null.</summary>
        private static string Valor(string ns, string consulta, string campo)
        {
            try
            {
                using (var busca = new ManagementObjectSearcher(ns, consulta))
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
            return null;
        }

        private static string V(string consulta, string campo)
        {
            return Valor(NS, consulta, campo);
        }

        /// <summary>
        /// Serial da BIOS — o identificador do ativo.
        ///
        /// Máquina virtual e placa genérica devolvem lixo aqui
        /// ("To be filled by O.E.M.", "00000000", "Default string"). O
        /// servidor recusa esses valores e a máquina vai para a fila de
        /// cadastro, onde alguém escolhe outro identificador.
        /// </summary>
        public static string Serial()
        {
            string s = V("SELECT SerialNumber FROM Win32_BIOS", "SerialNumber");
            if (s == null) return null;
            string t = s.Trim();
            string[] lixo = {
                "", "0", "00000000", "To be filled by O.E.M.",
                "To Be Filled By O.E.M.", "Default string", "None",
                "System Serial Number", "Not Specified", "N/A",
            };
            foreach (string l in lixo)
                if (string.Equals(t, l, StringComparison.OrdinalIgnoreCase)) return null;
            if (t.StartsWith("VMware-", StringComparison.OrdinalIgnoreCase)) return null;
            if (t.StartsWith("0000-0000", StringComparison.Ordinal)) return null;
            return t;
        }

        /// <summary>
        /// Identificador derivado, quando a BIOS não tem serial de fábrica.
        ///
        /// ## Por que o MachineGuid
        ///
        /// Placa de montagem própria devolve `To be filled by O.E.M.` — igual
        /// em milhares de máquinas. Usar isso como identificador faria todas
        /// virarem um registro só.
        ///
        /// O Windows gera um GUID único por instalação, em
        /// `HKLM\SOFTWARE\Microsoft\Cryptography\MachineGuid`. Ele existe em
        /// qualquer máquina, **inclusive branca**, e não muda entre reinícios.
        ///
        /// O prefixo `OEM-` deixa óbvio, na tela, que aquele identificador não
        /// veio do fabricante.
        ///
        /// **Limitação**: formatar o PC gera outro GUID, e a máquina vira um
        /// ativo novo. Para máquina branca é o preço de não ter serial.
        /// </summary>
        public static string IdentificadorDerivado()
        {
            try
            {
                using (var chave = Microsoft.Win32.Registry.LocalMachine.OpenSubKey(
                    @"SOFTWARE\Microsoft\Cryptography"))
                {
                    if (chave != null)
                    {
                        object g = chave.GetValue("MachineGuid");
                        if (g != null)
                        {
                            string guia = g.ToString().Replace("-", "").Trim();
                            if (guia.Length >= 12)
                                return "OEM-" + guia.Substring(0, 12).ToUpperInvariant();
                        }
                    }
                }
            }
            catch (Exception) { }

            // Último recurso: hostname. Menos estável (renomear muda), mas
            // melhor que ficar sem identificador nenhum.
            return "HOST-" + Environment.MachineName.ToUpperInvariant();
        }

        /// <summary>Soma dos pentes de memória, em GB.</summary>
        private static int RamGb()
        {
            try
            {
                long total = 0;
                using (var busca = new ManagementObjectSearcher(
                    NS, "SELECT Capacity FROM Win32_PhysicalMemory"))
                    foreach (ManagementObject m in busca.Get())
                    {
                        object c = m["Capacity"];
                        if (c != null) total += Convert.ToInt64(c, CultureInfo.InvariantCulture);
                    }
                return (int)Math.Round(total / 1073741824.0);
            }
            catch (Exception) { return 0; }
        }

        /// <summary>Capacidade somada dos discos físicos, em GB.</summary>
        private static int DiscoGb()
        {
            try
            {
                long total = 0;
                using (var busca = new ManagementObjectSearcher(
                    NS, "SELECT Size FROM Win32_DiskDrive"))
                    foreach (ManagementObject m in busca.Get())
                    {
                        object s = m["Size"];
                        if (s != null) total += Convert.ToInt64(s, CultureInfo.InvariantCulture);
                    }
                return (int)Math.Round(total / 1073741824.0);
            }
            catch (Exception) { return 0; }
        }

        private static List<Dictionary<string, object>> Discos()
        {
            var saida = new List<Dictionary<string, object>>();
            try
            {
                using (var busca = new ManagementObjectSearcher(
                    NS, "SELECT Model, SerialNumber, Size, MediaType FROM Win32_DiskDrive"))
                    foreach (ManagementObject m in busca.Get())
                    {
                        long bytes = m["Size"] == null ? 0
                            : Convert.ToInt64(m["Size"], CultureInfo.InvariantCulture);
                        saida.Add(new Dictionary<string, object> {
                            { "modelo", Texto(m["Model"]) },
                            { "serial", Texto(m["SerialNumber"]) },
                            { "gb", (int)Math.Round(bytes / 1073741824.0) },
                            { "tipo", Texto(m["MediaType"]) },
                        });
                    }
            }
            catch (Exception) { }
            return saida;
        }

        // ------------------------------------------------------------------
        // Saúde da máquina: o que a ficha do ativo transforma em alertas.
        //
        // Cada coletor devolve null quando o dado não existe (desktop sem
        // bateria, servidor sem Central de Segurança) — ausência não é erro.
        // ------------------------------------------------------------------

        /// <summary>Uso da unidade do sistema (C:): total, livre e percentual.</summary>
        private static Dictionary<string, object> DiscoSistema()
        {
            try
            {
                string unidade = (Environment.GetEnvironmentVariable("SystemDrive") ?? "C:").TrimEnd('\\');
                using (var busca = new ManagementObjectSearcher(NS,
                    "SELECT Size, FreeSpace FROM Win32_LogicalDisk WHERE DeviceID = '" + unidade.Replace("'", "") + "'"))
                    foreach (ManagementObject m in busca.Get())
                    {
                        if (m["Size"] == null || m["FreeSpace"] == null) continue;
                        double total = Convert.ToDouble(m["Size"], CultureInfo.InvariantCulture);
                        double livre = Convert.ToDouble(m["FreeSpace"], CultureInfo.InvariantCulture);
                        if (total <= 0) continue;
                        return new Dictionary<string, object> {
                            { "unidade", unidade },
                            { "total_gb", (int)Math.Round(total / 1073741824.0) },
                            { "livre_gb", (int)Math.Round(livre / 1073741824.0) },
                            { "uso_pct", (int)Math.Round((total - livre) / total * 100) },
                        };
                    }
            }
            catch (Exception) { }
            return null;
        }

        /// <summary>
        /// Carga e saúde da bateria. Saúde = capacidade de carga cheia hoje
        /// sobre a capacidade de projeto, as duas em root\wmi.
        /// </summary>
        private static Dictionary<string, object> Bateria()
        {
            try
            {
                string carga = V("SELECT EstimatedChargeRemaining FROM Win32_Battery", "EstimatedChargeRemaining");
                if (carga == null) return null;
                var saida = new Dictionary<string, object>();
                int c;
                if (int.TryParse(carga, NumberStyles.Integer, CultureInfo.InvariantCulture, out c))
                    saida["carga_pct"] = Math.Min(100, c);
                string cheia = Valor(NS_WMI, "SELECT FullChargedCapacity FROM BatteryFullChargedCapacity", "FullChargedCapacity");
                string projeto = Valor(NS_WMI, "SELECT DesignedCapacity FROM BatteryStaticData", "DesignedCapacity");
                double vCheia, vProjeto;
                if (cheia != null && projeto != null
                    && double.TryParse(cheia, NumberStyles.Float, CultureInfo.InvariantCulture, out vCheia)
                    && double.TryParse(projeto, NumberStyles.Float, CultureInfo.InvariantCulture, out vProjeto)
                    && vProjeto > 0)
                    saida["saude_pct"] = (int)Math.Round(Math.Min(100, vCheia / vProjeto * 100));
                return saida;
            }
            catch (Exception) { return null; }
        }

        /// <summary>
        /// Antivírus registrados na Central de Segurança do Windows.
        ///
        /// `productState` traz dois bits que importam: 0x1000 = ligado e
        /// 0x10 = definições desatualizadas. Para o Defender, a idade exata
        /// das definições vem de MSFT_MpComputerStatus.
        /// </summary>
        private static List<Dictionary<string, object>> Antivirus()
        {
            var saida = new List<Dictionary<string, object>>();
            try
            {
                using (var busca = new ManagementObjectSearcher(
                    "root\\SecurityCenter2", "SELECT displayName, productState FROM AntiVirusProduct"))
                    foreach (ManagementObject m in busca.Get())
                    {
                        long estado = m["productState"] == null ? 0
                            : Convert.ToInt64(m["productState"], CultureInfo.InvariantCulture);
                        saida.Add(new Dictionary<string, object> {
                            { "nome", Texto(m["displayName"]) },
                            { "ativo", (estado & 0x1000) != 0 },
                            { "atualizado", (estado & 0x10) == 0 },
                        });
                    }
            }
            catch (Exception) { }
            try
            {
                string idade = Valor("root\\Microsoft\\Windows\\Defender",
                    "SELECT AntivirusSignatureAge FROM MSFT_MpComputerStatus", "AntivirusSignatureAge");
                int dias;
                if (idade != null && int.TryParse(idade, NumberStyles.Integer, CultureInfo.InvariantCulture, out dias))
                    foreach (var av in saida)
                    {
                        string nome = av["nome"] as string;
                        if (nome != null && nome.IndexOf("Defender", StringComparison.OrdinalIgnoreCase) >= 0)
                            av["assinatura_dias"] = dias;
                    }
            }
            catch (Exception) { }
            return saida;
        }

        /// <summary>
        /// BitLocker na unidade do sistema. Exige privilégio de administrador
        /// — o serviço roda como SYSTEM; na coleta manual sem elevação o
        /// campo simplesmente não vai.
        /// </summary>
        private static Dictionary<string, object> BitLocker()
        {
            try
            {
                string unidade = (Environment.GetEnvironmentVariable("SystemDrive") ?? "C:").TrimEnd('\\');
                string protecao = Valor("root\\CIMV2\\Security\\MicrosoftVolumeEncryption",
                    "SELECT ProtectionStatus FROM Win32_EncryptableVolume WHERE DriveLetter = '" + unidade.Replace("'", "") + "'",
                    "ProtectionStatus");
                if (protecao == null) return null;
                return new Dictionary<string, object> {
                    { "unidade", unidade },
                    { "protegido", protecao == "1" },
                };
            }
            catch (Exception) { return null; }
        }

        private static List<Dictionary<string, object>> Rede()
        {
            var saida = new List<Dictionary<string, object>>();
            try
            {
                using (var busca = new ManagementObjectSearcher(NS,
                    "SELECT Description, MACAddress, IPAddress FROM Win32_NetworkAdapterConfiguration " +
                    "WHERE IPEnabled = True"))
                    foreach (ManagementObject m in busca.Get())
                    {
                        var ips = new List<string>();
                        string[] arr = m["IPAddress"] as string[];
                        if (arr != null)
                            foreach (string ip in arr)
                                if (ip != null && ip.IndexOf(':') < 0) ips.Add(ip);

                        saida.Add(new Dictionary<string, object> {
                            { "adaptador", Texto(m["Description"]) },
                            { "mac", Texto(m["MACAddress"]) },
                            { "ips", ips },
                        });
                    }
            }
            catch (Exception) { }
            return saida;
        }

        private static List<Dictionary<string, object>> Monitores()
        {
            var saida = new List<Dictionary<string, object>>();
            try
            {
                using (var busca = new ManagementObjectSearcher(NS_WMI,
                    "SELECT ManufacturerName, UserFriendlyName, SerialNumberID FROM WmiMonitorID"))
                    foreach (ManagementObject m in busca.Get())
                    {
                        saida.Add(new Dictionary<string, object> {
                            { "fabricante", TextoUInt16(m["ManufacturerName"]) },
                            { "modelo", TextoUInt16(m["UserFriendlyName"]) },
                            { "serial", TextoUInt16(m["SerialNumberID"]) },
                        });
                    }
            }
            catch (Exception) { }
            return saida;
        }

        /// <summary>WmiMonitorID devolve arrays de ushort — é texto em UTF-16.</summary>
        private static string TextoUInt16(object valor)
        {
            ushort[] arr = valor as ushort[];
            if (arr == null) return null;
            var sb = new StringBuilder();
            foreach (ushort u in arr)
            {
                if (u == 0) break;
                sb.Append((char)u);
            }
            string s = sb.ToString().Trim();
            return s.Length == 0 ? null : s;
        }

        private static string Texto(object v)
        {
            if (v == null) return null;
            string s = Convert.ToString(v, CultureInfo.InvariantCulture).Trim();
            return s.Length == 0 ? null : s;
        }

        private static Dictionary<string, object> Dicionario()
        {
            return new Dictionary<string, object>();
        }

        /// <summary>Quem está logado na sessão interativa.</summary>
        private static string UsuarioLogado()
        {
            string u = V("SELECT UserName FROM Win32_ComputerSystem", "UserName");
            if (u != null) return u;
            try
            {
                object v = Environment.GetEnvironmentVariable("USERNAME");
                object d = Environment.GetEnvironmentVariable("USERDOMAIN");
                if (v != null && d != null) return d + "\\" + v;
            }
            catch (Exception) { }
            return null;
        }

        /// <summary>Monta o objeto que será enviado ao servidor.</summary>
        public static Dictionary<string, object> Inventario()
        {
            return Inventario(null);
        }

        /// <summary>
        /// Inventário com usuários informados de fora.
        ///
        /// O serviço roda como SYSTEM e não tem sessão: `Win32_ComputerSystem.UserName`
        /// vem vazio. A lista vem de `WTSEnumerateSessions`, que enxerga as
        /// sessões da máquina sem precisar de uma.
        /// </summary>
        public static Dictionary<string, object> Inventario(List<string> usuariosForcados)
        {
            var basico = Dicionario();
            basico["fabricante"] = V("SELECT Manufacturer FROM Win32_ComputerSystem", "Manufacturer");
            basico["modelo"] = V("SELECT Model FROM Win32_ComputerSystem", "Model");
            basico["cpu"] = V("SELECT Name FROM Win32_Processor", "Name");
            basico["ram_gb"] = RamGb();
            basico["armazenamento_gb"] = DiscoGb();
            basico["so"] = V("SELECT Caption FROM Win32_OperatingSystem", "Caption");
            basico["dominio"] = V("SELECT Domain FROM Win32_ComputerSystem", "Domain");

            var detalhes = Dicionario();
            detalhes["bios_versao"] = V("SELECT SMBIOSBIOSVersion FROM Win32_BIOS", "SMBIOSBIOSVersion");
            detalhes["placa_mae"] = V("SELECT Product FROM Win32_BaseBoard", "Product");
            detalhes["placa_mae_fabricante"] = V("SELECT Manufacturer FROM Win32_BaseBoard", "Manufacturer");
            detalhes["discos"] = Discos();
            detalhes["rede"] = Rede();
            detalhes["monitores"] = Monitores();
            detalhes["gpu"] = V("SELECT Name FROM Win32_VideoController", "Name");
            var discoSistema = DiscoSistema();
            if (discoSistema != null) detalhes["disco_sistema"] = discoSistema;
            var bateria = Bateria();
            if (bateria != null && bateria.Count > 0) detalhes["bateria"] = bateria;
            var antivirus = Antivirus();
            if (antivirus.Count > 0) detalhes["antivirus"] = antivirus;
            var bitlocker = BitLocker();
            if (bitlocker != null) detalhes["bitlocker"] = bitlocker;
            string usuario = usuariosForcados != null && usuariosForcados.Count > 0
                ? string.Join(", ", usuariosForcados)
                : UsuarioLogado();
            detalhes["usuario_logado"] = usuario;

            string boot = V("SELECT LastBootUpTime FROM Win32_OperatingSystem", "LastBootUpTime");
            detalhes["ultimo_boot"] = boot;
            detalhes["uptime_horas"] = UptimeHoras(boot);

            var raiz = Dicionario();
            // Serial da BIOS quando existe; senao, o derivado do MachineGuid.
            // Sem isso a maquina branca nunca se registra.
            string serialFinal = Serial();
            if (string.IsNullOrEmpty(serialFinal)) serialFinal = IdentificadorDerivado();
            raiz["serial"] = serialFinal;
            raiz["hostname"] = Environment.MachineName;
            raiz["usuario"] = usuario;
            raiz["coletado_em"] = DateTime.Now.ToString("yyyy-MM-ddTHH:mm:sszzz", CultureInfo.InvariantCulture);
            raiz["basico"] = basico;
            raiz["detalhes"] = detalhes;
            return raiz;
        }

        private static int UptimeHoras(string bootWmi)
        {
            if (bootWmi == null) return 0;
            try
            {
                DateTime quando = ManagementDateTimeConverter.ToDateTime(bootWmi);
                double h = (DateTime.Now - quando).TotalHours;
                return h < 0 ? 0 : (int)Math.Round(h);
            }
            catch (Exception) { return 0; }
        }
    }

    /// <summary>Comunicação com o servidor Nexus.</summary>
    public static class Canal
    {
        /// <summary>JSON sem escapar acentos — o servidor espera UTF-8.</summary>
        public static string Json(object obj)
        {
            var ser = new JavaScriptSerializer { MaxJsonLength = int.MaxValue };
            return ser.Serialize(obj);
        }

        /// <summary>
        /// POST simples com HttpWebRequest.
        ///
        /// `HttpClient` não existe no .NET 4.0 sem referência extra, e o
        /// `csc.exe` do Framework não traz. `HttpWebRequest` está em toda
        /// instalação.
        /// </summary>
        public static string Post(string url, string corpo, string token, bool permitirRedirecionamento = true)
        {
            var req = (HttpWebRequest)WebRequest.Create(url);
            req.Method = "POST";
            req.AllowAutoRedirect = permitirRedirecionamento;
            req.ContentType = "application/json; charset=utf-8";
            req.Timeout = 30000;
            req.ReadWriteTimeout = 30000;
            req.UserAgent = "NexusAgente/1.0";
            if (token != null) req.Headers["Authorization"] = "Bearer " + token;

            byte[] bytes = Encoding.UTF8.GetBytes(corpo);
            req.ContentLength = bytes.Length;
            using (var s = req.GetRequestStream()) s.Write(bytes, 0, bytes.Length);

            try
            {
                using (var resp = (HttpWebResponse)req.GetResponse())
                using (var leitor = new StreamReader(resp.GetResponseStream(), Encoding.UTF8))
                    return leitor.ReadToEnd();
            }
            catch (WebException ex)
            {
                // O corpo do erro traz a razão ("ativo_nao_cadastrado"), e é
                // isso que precisa ser mostrado — não "erro 404".
                if (ex.Response != null)
                    using (var leitor = new StreamReader(ex.Response.GetResponseStream(), Encoding.UTF8))
                        throw new Exception(leitor.ReadToEnd());
                throw;
            }
        }
    }

    public static class Programa
    {
        /// <summary>Lê `--chave valor` da linha de comando.</summary>
        private static string Opcao(string[] args, string nome)
        {
            for (int i = 0; i < args.Length - 1; i++)
                if (string.Equals(args[i], "--" + nome, StringComparison.OrdinalIgnoreCase))
                    return args[i + 1];
            return null;
        }

        [STAThread]
        public static int Main(string[] args)
        {
            string modo = args.Length > 0 ? args[0].ToLowerInvariant() : "bandeja";

            // `--servico` é como o Windows inicia este executável. Sem a flag,
            // ele se comporta como console — necessário para os modos
            // `coletar`, `registrar` e `enviar` durante a instalação.

            if (modo == "--servico" || modo == "-servico")
            {
                EntradaServico.Rodar();
                return 0;
            }

            if (modo == "bandeja" || modo == "tray" || modo == "--logon")
                return EntradaBandeja.Iniciar(modo == "--logon");
            if (modo == "iniciar-servico")
            {
                try { return Privilegio.ExecutarOperacao(modo); }
                catch (Exception) { return 1; }
            }

            // Os modos abaixo precisam de console. `Preparar` anexa ao console
            // do processo pai — funciona chamado do PowerShell, e nao abre
            // janela nenhuma se o binario for iniciado por duplo clique.
            if (modo == "coletar")
            {
                ConsoleSobDemanda.Preparar();
                return Comandos.Coletar();
            }

            if (modo == "registrar" || modo == "preparar-vinculo")
            {
                ConsoleSobDemanda.Preparar();
                string servidor = Opcao(args, "servidor");
                string codigo = Opcao(args, "codigo");
                return modo == "registrar" ? Comandos.Registrar(servidor, codigo)
                    : Comandos.PrepararVinculo(servidor, codigo);
            }


            if (modo == "software")
            {
                ConsoleSobDemanda.Preparar();
                var lista = ColetorSoftware.Coletar();
                Console.WriteLine(Canal.Json(
                    new Dictionary<string, object> { { "software", lista } }));
                return 0;
            }

            if (modo == "enviar-software")
            {
                ConsoleSobDemanda.Preparar();
                return Comandos.EnviarSoftware();
            }

            if (modo == "enviar")
            {
                ConsoleSobDemanda.Preparar();
                return Comandos.Enviar();
            }

            ConsoleSobDemanda.Preparar();
            Console.Error.WriteLine("Modo desconhecido: " + modo);
            Console.Error.WriteLine("Uso:");
            Console.Error.WriteLine("  agente.exe coletar");
            Console.Error.WriteLine("  agente.exe registrar --servidor URL --codigo CODIGO");
            Console.Error.WriteLine("  agente.exe enviar");
            Console.Error.WriteLine("  agente.exe bandeja          (ou sem argumento: ícone e janela do agente)");
            Console.Error.WriteLine("  agente.exe --servico        (uso do Windows)");
            return 2;
        }

    }
}
