using System;
using System.IO;
using System.Security.AccessControl;
using System.Security.Principal;
using System.Text;
using System.Web.Script.Serialization;
using Microsoft.Win32;

namespace AgenteNexus
{
    /// <summary>
    /// Modo de teste, sem serviço: ligado quando o executável está instalado
    /// na pasta do usuário (%LOCALAPPDATA%), como faz o installer_nexus.exe.
    ///
    /// Nesse modo o próprio ícone da bandeja coleta e envia, e a configuração
    /// fica em %LOCALAPPDATA%\Nexus\Agente. Só funciona com o usuário logado e
    /// qualquer pessoa na sessão pode fechar a coleta — serve para testar, não
    /// para o parque. A instalação pelo MSI (Program Files) continua com o serviço.
    /// </summary>
    internal static class Modo
    {
        internal static readonly bool Autonomo = Detectar();

        private static bool Detectar()
        {
            try
            {
                string local = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData).TrimEnd('\\') + "\\";
                string exe = System.Reflection.Assembly.GetExecutingAssembly().Location;
                return exe.StartsWith(local, StringComparison.OrdinalIgnoreCase);
            }
            catch (Exception) { return false; }
        }

        internal static string PastaUsuario()
        {
            string pasta = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Nexus", "Agente");
            Directory.CreateDirectory(pasta);
            return pasta;
        }
    }

    internal static class DadosProtegidos
    {
        internal static readonly SecurityIdentifier Sistema = new SecurityIdentifier(WellKnownSidType.LocalSystemSid, null);
        internal static readonly SecurityIdentifier Administradores = new SecurityIdentifier(WellKnownSidType.BuiltinAdministratorsSid, null);

        internal static string Arquivo()
        {
            if (Modo.Autonomo) return Path.Combine(Modo.PastaUsuario(), "agente.json");
            var pasta = new DirectoryInfo(Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.CommonApplicationData), "NexusAgente.Dados"));
            if (!pasta.Exists)
            {
                var politica = new DirectorySecurity();
                politica.SetAccessRuleProtection(true, false);
                politica.SetOwner(Administradores);
                foreach (var sid in new[] { Sistema, Administradores })
                    politica.AddAccessRule(new FileSystemAccessRule(sid, FileSystemRights.FullControl,
                        InheritanceFlags.ContainerInherit | InheritanceFlags.ObjectInherit,
                        PropagationFlags.None, AccessControlType.Allow));
                pasta.Create(politica);
            }
            pasta.Refresh();
            if ((pasta.Attributes & FileAttributes.ReparsePoint) != 0)
                throw new UnauthorizedAccessException();
            var seguranca = pasta.GetAccessControl(AccessControlSections.Owner | AccessControlSections.Access);
            var dono = (SecurityIdentifier)seguranca.GetOwner(typeof(SecurityIdentifier));
            if ((!dono.Equals(Sistema) && !dono.Equals(Administradores)) || !seguranca.AreAccessRulesProtected)
                throw new UnauthorizedAccessException();
            foreach (FileSystemAccessRule regra in seguranca.GetAccessRules(true, true, typeof(SecurityIdentifier)))
                if (regra.AccessControlType == AccessControlType.Allow &&
                    !regra.IdentityReference.Equals(Sistema) && !regra.IdentityReference.Equals(Administradores))
                    throw new UnauthorizedAccessException();
            return Path.Combine(pasta.FullName, "agente.json");
        }

        internal static void GravarAtomico(string caminho, object dados)
        {
            string temporario = caminho + "." + Guid.NewGuid().ToString("N") + ".tmp";
            try
            {
                byte[] bytes = Encoding.UTF8.GetBytes(new JavaScriptSerializer().Serialize(dados));
                using (var fluxo = new FileStream(temporario, FileMode.CreateNew, FileAccess.Write, FileShare.None))
                {
                    fluxo.Write(bytes, 0, bytes.Length);
                    fluxo.Flush(true);
                }
                if (File.Exists(caminho)) File.Replace(temporario, caminho, null);
                else File.Move(temporario, caminho);
            }
            finally
            {
                if (File.Exists(temporario)) File.Delete(temporario);
            }
        }
    }

    public class StatusVinculo
    {
        public string Servidor { get; set; }
        public int AtivoId { get; set; }
        public bool RegistroPendente { get; set; }
        public int IntervaloInventarioMinutos { get; set; }
        public string Erro { get; set; }
        // Agente 1.2: situação na fila de aprovação do Nexus.
        public string Estado { get; set; }
        public string Mensagem { get; set; }
        public string Conferencia { get; set; }
        public string Protecao { get; set; }
        public string Dominio { get; set; }
    }

    internal static class EstadoPainel
    {
        private const string Chave = @"SOFTWARE\Nexus\Agente\Painel";
        private const string Valor = "Estado";

        internal static StatusVinculo Gerar(Configuracao cfg, string erro)
        {
            Uri endereco;
            string servidor = null;
            if (cfg != null && Uri.TryCreate(cfg.Servidor, UriKind.Absolute, out endereco)
                && (endereco.Scheme == Uri.UriSchemeHttps || endereco.Scheme == Uri.UriSchemeHttp))
                servidor = new UriBuilder(endereco) { UserName = "", Password = "", Query = "", Fragment = "" }.Uri.AbsoluteUri.TrimEnd('/');
            return new StatusVinculo
            {
                Servidor = servidor,
                AtivoId = cfg == null ? 0 : cfg.AtivoId,
                RegistroPendente = cfg != null && cfg.RegistroPendente,
                IntervaloInventarioMinutos = cfg == null ? 0 : cfg.MinutosEntreColetas(),
                Erro = erro,
                Estado = cfg == null || cfg.DispositivoId <= 0 ? null : cfg.EstadoDispositivo,
                Mensagem = cfg == null ? null : cfg.MensagemDispositivo,
                Conferencia = cfg == null ? null : cfg.CodigoConferencia,
                Protecao = cfg == null ? null : cfg.ProtecaoChave,
                Dominio = cfg == null ? null : cfg.DominioMaquina,
            };
        }

        internal static void Publicar(Configuracao cfg, string erro = null)
        {
            try
            {
                var bruto = new JavaScriptSerializer().Serialize(Gerar(cfg, erro));
                using (var registro = RegistryKey.OpenBaseKey(RegistryHive.LocalMachine, RegistryView.Registry64))
                using (var painel = registro.CreateSubKey(Chave))
                    painel.SetValue(Valor, bruto, RegistryValueKind.String);
            }
            catch (UnauthorizedAccessException) { }
            catch (IOException) { }
            catch (System.Security.SecurityException) { }
        }

        internal static StatusVinculo Ler()
        {
            try
            {
                using (var registro = RegistryKey.OpenBaseKey(RegistryHive.LocalMachine, RegistryView.Registry64))
                using (var painel = registro.OpenSubKey(Chave))
                {
                    var bruto = painel == null ? null : painel.GetValue(Valor) as string;
                    return string.IsNullOrEmpty(bruto) ? null : new JavaScriptSerializer().Deserialize<StatusVinculo>(bruto);
                }
            }
            catch (UnauthorizedAccessException) { return null; }
            catch (IOException) { return null; }
            catch (System.Security.SecurityException) { return null; }
            catch (ArgumentException) { return null; }
            catch (InvalidOperationException) { return null; }
        }
    }
}
