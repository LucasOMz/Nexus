using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Text;
using System.Web.Script.Serialization;

namespace AgenteNexus
{
    /// <summary>Marca incorporada ao executável e compartilhada pela bandeja.</summary>
    public static class Icones
    {
        private static readonly Icon Marca =
            CarregarIcone();

        private static Icon CarregarIcone()
        {
            using (var fonte = typeof(Icones).Assembly.GetManifestResourceStream("Nexus.ico"))
            using (var ico = new Icon(fonte))
                return (Icon)ico.Clone();
        }

        public static Icon Criar()
        {
            return Marca;
        }
    }

    /// <summary>Último resultado de envio, gravado pelo agente.</summary>
    public class EstadoLocal
    {
        public string UltimoEnvio { get; set; }
        public string UltimoSucesso { get; set; }
        public bool Ok { get; set; }
        public string Mensagem { get; set; }

        private static string Arquivo()
        {
            string pasta = Operacao.PastaDados();
            return Path.Combine(pasta, "estado.json");
        }

        public static EstadoLocal Ler()
        {
            try
            {
                string caminho = Operacao.ArquivoParaLeitura("estado.json");
                if (!File.Exists(caminho)) return new EstadoLocal();
                return new JavaScriptSerializer()
                    .Deserialize<EstadoLocal>(File.ReadAllText(caminho, Encoding.UTF8))
                    ?? new EstadoLocal();
            }
            catch (Exception) { return new EstadoLocal(); }
        }

        public static void Gravar(bool ok, string mensagem)
        {
            try
            {
                string pasta = Operacao.PastaDados();
                if (!Directory.Exists(pasta)) return;

                var anterior = Ler();
                var agora = DateTime.Now.ToString("o");
                var novo = new EstadoLocal
                {
                    UltimoEnvio = agora,
                    UltimoSucesso = ok ? agora : anterior.UltimoSucesso,
                    Ok = ok,
                    Mensagem = mensagem,
                };
                DadosProtegidos.GravarAtomico(Arquivo(), novo);
            }
            catch (Exception) { }
        }
    }

    /// <summary>Onde ficam os dados, com fallback quando falta permissão.</summary>
    public static class Operacao
    {
        private static string _pasta;

        private static string PastaComum()
        {
            return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.CommonApplicationData), "Nexus");
        }

        public static string ArquivoParaLeitura(string nome)
        {
            if (Modo.Autonomo) return Path.Combine(PastaDados(), nome);
            string comum = Path.Combine(PastaComum(), nome);
            return File.Exists(comum) ? comum : Path.Combine(PastaDados(), nome);
        }

        /// <summary>
        /// `%ProgramData%\Nexus`, ou `%LOCALAPPDATA%\Nexus\Agente` quando o
        /// primeiro não é gravável.
        ///
        /// O serviço roda como SYSTEM e grava no ProgramData. A bandeja roda
        /// como usuário comum e pode não ter permissão lá — daí o fallback.
        /// </summary>
        public static string PastaDados()
        {
            if (_pasta != null) return _pasta;
            if (Modo.Autonomo) return _pasta = Modo.PastaUsuario();

            string comum = PastaComum();
            try
            {
                if (!Directory.Exists(comum)) Directory.CreateDirectory(comum);
                // Testa escrita real: existir não garante poder gravar.
                string teste = Path.Combine(comum, ".teste");
                File.WriteAllText(teste, "x");
                File.Delete(teste);
                _pasta = comum;
                return _pasta;
            }
            catch (Exception) { }

            _pasta = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "Nexus", "Agente");
            try { Directory.CreateDirectory(_pasta); } catch (Exception) { }
            return _pasta;
        }
    }
}
