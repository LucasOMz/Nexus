// =====================================================================
// NexusAgente-Setup.exe — instalador oficial do Agente Nexus (com serviço)
// =====================================================================
//
// Um .exe com a tela de vidro do Nexus e o MSI dentro (recurso "Nexus.msi").
// O MSI continua fazendo o trabalho pesado — serviço do Windows, ACLs,
// atualização e remoção limpas —, só que em silêncio (`msiexec /qn`): quem
// vê a instalação vê esta janela, não o assistente cinza do Windows.
//
// ## Linha de comando (terminal administrativo, GPO, Intune, PDQ…)
//
//   NexusAgente-Setup.exe --quiet [--servidor URL --codigo CODIGO]
//   NexusAgente-Setup.exe --uninstall [--quiet]
//
// Códigos de saída: 0 ok · 3010 ok, reinício pendente · 2 uso inválido ·
// outro valor = código do msiexec. Log: %TEMP%\NexusAgente-Setup.log
// =====================================================================

using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;
using System.ServiceProcess;
using System.Threading;
using System.Windows;
using System.Windows.Controls;
using Nexus.Vidro;

[assembly: AssemblyTitle("Instalador do Agente Nexus")]
[assembly: AssemblyDescription("Instala o Agente Nexus (serviço de inventário do Windows).")]
[assembly: AssemblyCompany("Nexus")]
[assembly: AssemblyProduct("Agente Nexus")]
[assembly: AssemblyCopyright("Nexus")]
[assembly: AssemblyVersion("1.2.0.0")]
[assembly: AssemblyFileVersion("1.2.0.0")]

namespace SetupNexus
{
    internal static class Pacote
    {
        internal static string Pasta
        {
            get
            {
                string pf = Environment.GetEnvironmentVariable("ProgramW6432");
                if (string.IsNullOrEmpty(pf)) pf = Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles);
                return Path.Combine(pf, "Nexus", "Agente");
            }
        }
        internal static string Exe { get { return Path.Combine(Pasta, "agente.exe"); } }
        internal static bool Instalado { get { return File.Exists(Exe); } }
        internal static string Log { get { return Path.Combine(Path.GetTempPath(), "NexusAgente-Setup.log"); } }

        internal static string Versao
        {
            get { return Assembly.GetExecutingAssembly().GetName().Version.ToString(3); }
        }

        /// <summary>O agente de teste (sem serviço, por usuário) também está instalado?</summary>
        internal static bool TesteInstalado
        {
            get
            {
                return File.Exists(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                    "Programs", "Nexus Agente", "agente.exe"));
            }
        }

        /// <summary>Copia o MSI embutido para uma pasta temporária própria.</summary>
        internal static string ExtrairMsi()
        {
            string pasta = Path.Combine(Path.GetTempPath(), "NexusAgente-" + Guid.NewGuid().ToString("N"));
            Directory.CreateDirectory(pasta);
            string msi = Path.Combine(pasta, "NexusAgente-" + Versao + ".msi");
            using (var origem = Assembly.GetExecutingAssembly().GetManifestResourceStream("Nexus.msi"))
            using (var destino = File.Create(msi))
                origem.CopyTo(destino);
            return msi;
        }

        internal static void Limpar(string msi)
        {
            if (msi == null) return;
            try { Directory.Delete(Path.GetDirectoryName(msi), true); } catch (Exception) { }
        }

        private static int Msiexec(string argumentos)
        {
            var inicio = new ProcessStartInfo("msiexec.exe", argumentos) { UseShellExecute = false, CreateNoWindow = true };
            using (var p = Process.Start(inicio))
            {
                p.WaitForExit();
                return p.ExitCode;
            }
        }

        internal static int Instalar(string msi, string servidor, string codigo)
        {
            string args = "/i \"" + msi + "\" /qn /norestart";
            if (servidor != null) args += " SERVER=\"" + servidor + "\"";
            if (servidor != null && !string.IsNullOrEmpty(codigo)) args += " CODIGO=\"" + codigo + "\"";
            return Msiexec(args + " /L*v \"" + Log + "\"");
        }

        // UpgradeCode do nexus.wxs: o mesmo em todas as versões do agente.
        private const string UpgradeCode = "{8F3A2C41-7B6E-4D92-A1F5-3C8E9D2B6A47}";

        [DllImport("msi.dll", CharSet = CharSet.Unicode)]
        private static extern uint MsiEnumRelatedProducts(string upgradeCode, uint reservado, uint indice, StringBuilder produto);

        /// <summary>Códigos de produto do Agente Nexus instalados, de qualquer versão.</summary>
        private static List<string> ProdutosInstalados()
        {
            var lista = new List<string>();
            for (uint i = 0; ; i++)
            {
                var produto = new StringBuilder(39);
                if (MsiEnumRelatedProducts(UpgradeCode, 0, i, produto) != 0) break;
                lista.Add(produto.ToString());
            }
            return lista;
        }

        /// <summary>Remove o agente instalado, qualquer que seja a versão (não depende do MSI embutido).</summary>
        internal static int Remover()
        {
            int resultado = 0;
            foreach (string produto in ProdutosInstalados())
            {
                int r = Msiexec("/x " + produto + " /qn /norestart /L*v \"" + Log + "\"");
                if (!Sucesso(r)) return r;
                if (r != 0) resultado = r;
            }
            return resultado;
        }

        internal static bool Sucesso(int codigo) { return codigo == 0 || codigo == 3010 || codigo == 1641; }

        internal static string Explicar(int codigo)
        {
            switch (codigo)
            {
                case 1602: return "A instalação foi cancelada.";
                case 1603: return "O Windows Installer encontrou um erro fatal. Os detalhes estão no log: " + Log;
                case 1618: return "Outra instalação está em andamento no Windows. Aguarde ela terminar e tente de novo.";
                case 1625: return "Uma política do Windows bloqueia esta instalação.";
                case 1638: return "Já existe outra versão do Agente Nexus instalada. Remova-a em Aplicativos instalados e tente de novo.";
                default: return "O Windows Installer devolveu o código " + codigo + ". Os detalhes estão no log: " + Log;
            }
        }

        /// <summary>Espera o serviço ficar em execução (o MSI o inicia ao instalar).</summary>
        internal static void ConferirServico()
        {
            using (var s = new ServiceController("NexusAgente"))
            {
                try { s.WaitForStatus(ServiceControllerStatus.Running, TimeSpan.FromSeconds(30)); }
                catch (System.ServiceProcess.TimeoutException)
                {
                    throw new InvalidOperationException("O Agente Nexus foi instalado, mas o serviço não iniciou. "
                        + "Confira em services.msc ou no log: " + Log);
                }
            }
        }

        /// <summary>Para o serviço antes da remoção (o MSI pararia de qualquer forma).</summary>
        internal static void PararServico()
        {
            using (var s = new ServiceController("NexusAgente"))
            {
                try
                {
                    if (s.Status == ServiceControllerStatus.Stopped) return;
                    s.Stop();
                    s.WaitForStatus(ServiceControllerStatus.Stopped, TimeSpan.FromSeconds(30));
                }
                catch (InvalidOperationException) { }   // serviço não existe
                catch (System.ServiceProcess.TimeoutException) { }  // o MSI tenta de novo
            }
        }

        /// <summary>
        /// Abre o agente na sessão do usuário. Este instalador roda como
        /// administrador; pelo Explorer, o agente abre sem herdar a elevação.
        /// </summary>
        internal static void AbrirAgente()
        {
            Process.Start(new ProcessStartInfo("explorer.exe", "\"" + Exe + "\"") { UseShellExecute = false });
        }

        /// <summary>Confere servidor e código. Devolve a mensagem de erro, ou null.</summary>
        internal static string Validar(string servidor, string codigo)
        {
            if (servidor == null && codigo == null) return null;
            Uri endereco;
            if (servidor == null || !Uri.TryCreate(servidor, UriKind.Absolute, out endereco)
                || (endereco.Scheme != Uri.UriSchemeHttp && endereco.Scheme != Uri.UriSchemeHttps) || servidor.Contains("\""))
                return "Informe o endereço completo do Nexus, começando com https:// (ou deixe os dois campos em branco).";
            // Código opcional (agente 1.2): sem ele, a máquina entra na fila de aprovação.
            if (codigo != null && (codigo.Length < 4 || codigo.Contains("\"")))
                return "Código de instalação inválido. Deixe em branco para enviar a máquina à fila de aprovação.";
            return null;
        }
    }

    internal static class Programa
    {
        private static string Opcao(string[] args, string nome)
        {
            for (int i = 0; i < args.Length - 1; i++)
                if (string.Equals(args[i], "--" + nome, StringComparison.OrdinalIgnoreCase)) return args[i + 1];
            return null;
        }

        private static bool Tem(string[] args, string nome)
        {
            return args.Any(a => string.Equals(a, "--" + nome, StringComparison.OrdinalIgnoreCase));
        }

        [STAThread]
        private static int Main(string[] args)
        {
            bool remover = Tem(args, "uninstall");
            if (Tem(args, "quiet")) return Silencioso(args, remover);
            var app = new Application { ShutdownMode = ShutdownMode.OnMainWindowClose };
            V.CarregarTema(app);
            app.Run(new JanelaOficial(remover));
            return 0;
        }

        private static int Silencioso(string[] args, bool remover)
        {
            string msi = null;
            try
            {
                string servidor = Opcao(args, "servidor"), codigo = Opcao(args, "codigo");
                if (servidor != null) servidor = servidor.Trim().TrimEnd('/');
                if (!remover && Pacote.Validar(servidor, codigo) != null) return 2;
                if (remover) return Pacote.Remover();
                msi = Pacote.ExtrairMsi();
                return Pacote.Instalar(msi, servidor, codigo == null ? null : codigo.Trim());
            }
            catch (Exception) { return 1; }
            finally { Pacote.Limpar(msi); }
        }
    }

    /// <summary>A janela do instalador oficial: mesmo visual do instalador de teste.</summary>
    internal sealed class JanelaOficial : JanelaSetup
    {
        private readonly bool _remover;

        internal JanelaOficial(bool remover)
            : base(remover ? "Desinstalar o Agente Nexus" : "Instalar o Agente Nexus")
        {
            _remover = remover;
            Mostrar(remover ? PaginaRemover() : PaginaInicial());
        }

        protected override UIElement PaginaDeVolta()
        {
            return _remover ? PaginaRemover() : PaginaInicial();
        }

        // ================================================================ instalação

        private UIElement PaginaInicial()
        {
            var g = GradePagina();
            var s = new StackPanel();
            bool atualizar = Pacote.Instalado;
            s.Children.Add(V.Sobrelinha((atualizar ? "ATUALIZAÇÃO" : "INSTALAÇÃO") + "  ·  VERSÃO " + Pacote.Versao));
            s.Children.Add(V.Manchete(atualizar ? "Atualizar o\nAgente Nexus." : "Inventário desta\nmáquina, no Nexus.", 30));
            var corpo = V.Corpo("Instala o serviço do Windows que coleta e envia o inventário em segundo plano, "
                + "mesmo sem ninguém conectado. O ícone fica ao lado do relógio.");
            corpo.Margin = new Thickness(0, 0, 0, 16);
            s.Children.Add(corpo);

            var servidor = new TextBox();
            var codigo = new TextBox { CharacterCasing = CharacterCasing.Upper };
            var campos = new Grid { Margin = new Thickness(0, 10, 0, 0) };
            campos.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            campos.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(12) });
            campos.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(160) });
            campos.Children.Add(V.Campo("Endereço do Nexus", servidor));
            var campoCodigo = V.Campo("Código de instalação (opcional)", codigo);
            Grid.SetColumn(campoCodigo, 2);
            campos.Children.Add(campoCodigo);

            var opcoes = new StackPanel();
            opcoes.Children.Add(V.Sobrelinha(atualizar ? "CONEXÃO  ·  EM BRANCO MANTÉM O VÍNCULO ATUAL" : "CONEXÃO COM O NEXUS  ·  OPCIONAL"));
            opcoes.Children.Add(campos);
            opcoes.Children.Add(V.Separador());
            var servico = new DockPanel();
            var escudo = V.Glifo("\uE83D", 15, "AccentText");
            escudo.SetResourceReference(TextBlock.ForegroundProperty, "AccentText");
            escudo.Margin = new Thickness(0, 0, 10, 0);
            DockPanel.SetDock(escudo, Dock.Left);
            servico.Children.Add(escudo);
            var textoServico = new StackPanel();
            textoServico.Children.Add(V.Texto("Serviço do Windows", 13.5, "Text", FontWeights.SemiBold));
            textoServico.Children.Add(new TextBlock
            {
                Text = "Inicia sozinho com a máquina. Precisa de administrador para instalar.",
                FontSize = 11.5, Foreground = V.Res("TextMute"), TextWrapping = TextWrapping.Wrap, Margin = new Thickness(0, 2, 0, 0),
            });
            servico.Children.Add(textoServico);
            opcoes.Children.Add(servico);
            s.Children.Add(Cartao(opcoes, 18));

            var nota = new ContentControl();
            if (Pacote.TesteInstalado)
                nota.Content = V.Nota("O agente de teste (sem serviço) também está instalado aqui. Os dois enviariam o inventário "
                    + "desta máquina: remova o de teste em Aplicativos instalados.", "aviso");
            s.Children.Add(nota);
            g.Children.Add(s);

            var cancelar = V.Fantasma("Cancelar");
            cancelar.Click += delegate { Close(); };
            var instalar = V.Primario(atualizar ? "Atualizar" : "Instalar", "\uE896");
            instalar.IsDefault = true;
            instalar.Click += delegate
            {
                string url = servidor.Text.Trim().TrimEnd('/'), cod = codigo.Text.Trim();
                string u = url.Length > 0 ? url : null, c = cod.Length > 0 ? cod : null;
                string erro = Pacote.Validar(u, c);
                if (erro != null) { nota.Content = V.Nota(erro, "erro"); return; }
                Instalar(u, c, atualizar);
            };
            g.Children.Add(Botoes(cancelar, instalar));
            Loaded += delegate { if (Pagina.Content == g) servidor.Focus(); };
            return g;
        }

        private void Instalar(string servidor, string codigo, bool atualizar)
        {
            string msi = null;
            var etapas = new List<Etapa>
            {
                new Etapa("Preparando o pacote", () => msi = Pacote.ExtrairMsi()),
                new Etapa(atualizar ? "Atualizando o serviço do Windows" : "Instalando o serviço do Windows", () =>
                {
                    try
                    {
                        int r = Pacote.Instalar(msi, servidor, codigo);
                        if (!Pacote.Sucesso(r)) throw new InvalidOperationException(Pacote.Explicar(r));
                    }
                    finally { Pacote.Limpar(msi); }
                }),
                new Etapa("Conferindo o serviço", Pacote.ConferirServico),
            };
            Executar(etapas, atualizar ? "ATUALIZANDO" : "INSTALANDO", (atualizar ? "Atualizando o" : "Instalando o") + "\nAgente Nexus…",
                () => Mostrar(PaginaConcluida(servidor != null, atualizar)));
        }

        private UIElement PaginaConcluida(bool vinculando, bool atualizado)
        {
            var g = GradePagina();
            var s = new StackPanel();
            var selo = V.Selo("\uE73E", "Accent", 64, true);
            selo.Margin = new Thickness(0, 4, 0, 18);
            s.Children.Add(selo);
            s.Children.Add(V.Sobrelinha("CONCLUÍDO"));
            s.Children.Add(V.Manchete("Tudo pronto!", 30));
            string texto = vinculando
                ? "O serviço está instalado e já vincula esta máquina ao Nexus. O primeiro inventário chega em instantes."
                : atualizado
                    ? "O Agente Nexus foi atualizado. O serviço continua com o vínculo que já tinha."
                    : "O serviço está instalado. Para vincular, abra o agente e informe o endereço e o código do Nexus.";
            var corpo = V.Corpo(texto);
            corpo.Margin = new Thickness(0, 0, 0, 16);
            s.Children.Add(corpo);
            var abrir = V.Chave("Abrir o Agente Nexus agora", null, true);
            var info = new StackPanel();
            info.Children.Add(abrir);
            info.Children.Add(new TextBlock
            {
                Text = Pacote.Pasta, FontSize = 11.5, Foreground = V.Res("TextMute"), TextTrimming = TextTrimming.CharacterEllipsis,
                Margin = new Thickness(0, 4, 0, 0), ToolTip = Pacote.Pasta,
            });
            s.Children.Add(Cartao(info, 18));
            g.Children.Add(s);

            var concluir = V.Primario("Concluir", null);
            concluir.IsDefault = true;
            concluir.Click += delegate
            {
                if (abrir.IsChecked == true) try { Pacote.AbrirAgente(); } catch (Exception) { }
                Close();
            };
            g.Children.Add(Botoes(concluir));
            return g;
        }

        // ================================================================ desinstalação

        private UIElement PaginaRemover()
        {
            var g = GradePagina();
            var s = new StackPanel();
            s.Children.Add(V.Sobrelinha("DESINSTALAÇÃO  ·  VERSÃO " + Pacote.Versao));
            s.Children.Add(V.Manchete("Remover o\nAgente Nexus?", 30));
            var corpo = V.Corpo("O serviço do Windows, o ícone da bandeja e os arquivos do programa serão removidos. "
                + "A coleta desta máquina para até você instalar de novo.");
            corpo.Margin = new Thickness(0, 0, 0, 16);
            s.Children.Add(corpo);
            s.Children.Add(Cartao(new TextBlock
            {
                Text = Pacote.Pasta, FontSize = 12.5, Foreground = V.Res("TextDim"), TextTrimming = TextTrimming.CharacterEllipsis, ToolTip = Pacote.Pasta,
            }, 18));
            if (!Pacote.Instalado) s.Children.Add(V.Nota("O Agente Nexus não parece estar instalado nesta máquina.", "info"));
            g.Children.Add(s);

            var cancelar = V.Fantasma("Cancelar");
            cancelar.Click += delegate { Close(); };
            var remover = V.Primario("Desinstalar", "\uE74D");
            remover.Background = V.Res("Danger");
            remover.Click += delegate { Remover(); };
            g.Children.Add(Botoes(cancelar, remover));
            return g;
        }

        private void Remover()
        {
            var etapas = new List<Etapa>
            {
                new Etapa("Parando o serviço do Windows", Pacote.PararServico),
                new Etapa("Removendo o serviço, o ícone e os arquivos", () =>
                {
                    int r = Pacote.Remover();
                    if (!Pacote.Sucesso(r)) throw new InvalidOperationException(Pacote.Explicar(r));
                }),
            };
            Executar(etapas, "DESINSTALANDO", "Removendo o\nAgente Nexus…", () => Mostrar(PaginaRemovido()));
        }

        private UIElement PaginaRemovido()
        {
            var g = GradePagina();
            var s = new StackPanel();
            s.Children.Add(V.Sobrelinha("CONCLUÍDO"));
            s.Children.Add(V.Manchete("Agente Nexus\nremovido.", 30));
            s.Children.Add(V.Corpo("Para voltar, é só rodar o instalador de novo."));
            g.Children.Add(s);
            var fechar = V.Primario("Fechar", null);
            fechar.IsDefault = true;
            fechar.Click += delegate { Close(); };
            g.Children.Add(Botoes(fechar));
            return g;
        }

        /// <summary>Ferramenta de desenvolvimento: mostra uma página fixa para capturar a tela.</summary>
        internal void Demonstrar(string pagina)
        {
            if (pagina == "progresso")
            {
                Border barra;
                TextBlock status;
                var etapas = new List<Etapa>
                {
                    new Etapa("Preparando o pacote", null), new Etapa("Instalando o serviço do Windows", null), new Etapa("Conferindo o serviço", null),
                };
                Pagina.Content = PaginaProgresso("INSTALANDO", "Instalando o\nAgente Nexus…", etapas, out barra, out status);
                Marcar(etapas[0], true, status);
                Marcar(etapas[1], false, status);
                barra.Width = 200;
            }
            else if (pagina == "concluido") Pagina.Content = PaginaConcluida(true, false);
            else if (pagina == "erro") Pagina.Content = PaginaErro(new InvalidOperationException(Pacote.Explicar(1603)));
            else if (pagina == "removido") Pagina.Content = PaginaRemovido();
        }
    }
}
