// =====================================================================
// installer_nexus.exe — instalador de TESTE do Agente Nexus, sem serviço
// =====================================================================
//
// Instala só para o usuário atual, sem administrador, no mesmo molde do
// instalador do Peripheral Hub:
//
//   %LOCALAPPDATA%\Programs\Nexus Agente\agente.exe     o agente
//   %LOCALAPPDATA%\Programs\Nexus Agente\Desinstalar.exe cópia deste instalador
//   HKCU\...\Run\NexusAgenteTeste                       inicia com o Windows
//   HKCU\...\Uninstall\NexusAgenteTeste                 Aplicativos instalados
//   Menu Iniciar → Nexus Agente (teste)
//
// Instalado em %LOCALAPPDATA%, o agente entra sozinho no modo de teste: a
// bandeja coleta e envia, sem serviço. Para o parque, use o MSI.
//
// ## Linha de comando
//
//   installer_nexus.exe --quiet [--servidor URL --codigo CODIGO] [--sem-inicializacao]
//   installer_nexus.exe --uninstall [--quiet] [--purge]
//
// Códigos de saída: 0 ok · 1 falha · 2 uso inválido · 3 instalado, vínculo pendente.
// =====================================================================

using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Threading;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Effects;
using Microsoft.Win32;
using Nexus.Vidro;

[assembly: AssemblyTitle("Instalador de teste do Agente Nexus")]
[assembly: AssemblyDescription("Instala o Agente Nexus para o usuário atual, sem serviço, para testes.")]
[assembly: AssemblyCompany("Nexus")]
[assembly: AssemblyProduct("Agente Nexus")]
[assembly: AssemblyCopyright("Nexus")]
[assembly: AssemblyVersion("1.1.0.0")]
[assembly: AssemblyFileVersion("1.1.0.0")]

namespace InstaladorNexus
{
    internal static class Instalacao
    {
        internal const string Nome = "Nexus Agente (teste)";
        internal const string Chave = "NexusAgenteTeste";
        private const string ChaveRun = @"Software\Microsoft\Windows\CurrentVersion\Run";
        private const string ChaveUninstall = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\" + Chave;

        internal static string Pasta
        {
            get { return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Programs", "Nexus Agente"); }
        }
        internal static string Exe { get { return Path.Combine(Pasta, "agente.exe"); } }
        internal static string Desinstalador { get { return Path.Combine(Pasta, "Desinstalar.exe"); } }
        internal static string Dados
        {
            get { return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Nexus", "Agente"); }
        }
        private static string Atalho
        {
            get { return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Programs), Nome + ".lnk"); }
        }

        /// <summary>O agente com serviço (MSI) está instalado nesta máquina?</summary>
        internal static bool AgenteMsiInstalado
        {
            get
            {
                return File.Exists(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), @"Nexus\Agente\agente.exe"))
                    || File.Exists(@"C:\Program Files\Nexus\Agente\agente.exe");
            }
        }

        internal static string Versao
        {
            get { return Assembly.GetExecutingAssembly().GetName().Version.ToString(3); }
        }

        /// <summary>Fecha a bandeja que roda a partir da pasta instalada (atualização ou remoção).</summary>
        internal static void FecharAgente()
        {
            foreach (var p in Process.GetProcessesByName("agente"))
            {
                try
                {
                    if (string.Equals(p.MainModule.FileName, Exe, StringComparison.OrdinalIgnoreCase))
                    {
                        p.Kill();
                        p.WaitForExit(5000);
                    }
                }
                catch (Exception) { }
                finally { p.Dispose(); }
            }
        }

        internal static bool Instalado { get { return File.Exists(Exe); } }

        internal static bool AgenteAberto
        {
            get
            {
                foreach (var p in Process.GetProcessesByName("agente"))
                {
                    try { if (string.Equals(p.MainModule.FileName, Exe, StringComparison.OrdinalIgnoreCase)) return true; }
                    catch (Exception) { }
                    finally { p.Dispose(); }
                }
                return false;
            }
        }

        internal static void Instalar(bool inicializacao)
        {
            FecharAgente();
            CopiarArquivos();
            Registrar(inicializacao);
        }

        internal static void CopiarArquivos()
        {
            Directory.CreateDirectory(Pasta);
            string novo = Exe + ".novo";
            using (var origem = Assembly.GetExecutingAssembly().GetManifestResourceStream("Nexus.payload"))
            using (var destino = File.Create(novo))
                origem.CopyTo(destino);
            Repetir(() =>
            {
                if (File.Exists(Exe)) File.Delete(Exe);
                File.Move(novo, Exe);
            });
            string eu = Assembly.GetExecutingAssembly().Location;
            if (!string.Equals(Path.GetFullPath(eu), Path.GetFullPath(Desinstalador), StringComparison.OrdinalIgnoreCase))
                Repetir(() => File.Copy(eu, Desinstalador, true));
        }

        internal static void Registrar(bool inicializacao)
        {
            CriarAtalho();
            using (var k = Registry.CurrentUser.CreateSubKey(ChaveUninstall))
            {
                k.SetValue("DisplayName", Nome);
                k.SetValue("DisplayVersion", Versao);
                k.SetValue("Publisher", "Nexus");
                k.SetValue("DisplayIcon", Exe + ",0");
                k.SetValue("InstallLocation", Pasta);
                k.SetValue("InstallDate", DateTime.Now.ToString("yyyyMMdd"));
                k.SetValue("UninstallString", "\"" + Desinstalador + "\" --uninstall");
                k.SetValue("QuietUninstallString", "\"" + Desinstalador + "\" --uninstall --quiet");
                k.SetValue("EstimatedSize", (int)((new FileInfo(Exe).Length + new FileInfo(Desinstalador).Length) / 1024), RegistryValueKind.DWord);
                k.SetValue("NoModify", 1, RegistryValueKind.DWord);
                k.SetValue("NoRepair", 1, RegistryValueKind.DWord);
            }
            using (var k = Registry.CurrentUser.CreateSubKey(ChaveRun))
            {
                if (inicializacao) k.SetValue(Chave, "\"" + Exe + "\" --logon");
                else if (k.GetValue(Chave) != null) k.DeleteValue(Chave);
            }
        }

        /// <summary>Vincula ao Nexus pelo próprio agente. 0 = ok, 3 = pendente (tenta sozinho depois).</summary>
        internal static int Vincular(string servidor, string codigo)
        {
            var inicio = new ProcessStartInfo(Exe, "registrar --servidor \"" + servidor + "\" --codigo \"" + codigo + "\"")
            {
                UseShellExecute = false, CreateNoWindow = true, WorkingDirectory = Pasta,
            };
            using (var p = Process.Start(inicio))
            {
                if (!p.WaitForExit(90000)) { try { p.Kill(); } catch (Exception) { } return 1; }
                return p.ExitCode;
            }
        }

        internal static void AbrirAgente(bool janela)
        {
            Process.Start(new ProcessStartInfo(Exe, janela ? "" : "--logon") { UseShellExecute = false, WorkingDirectory = Pasta });
        }

        internal static void Desinstalar(bool apagarDados)
        {
            FecharAgente();
            RemoverRegistro();
            RemoverArquivos(apagarDados);
            AgendarRemocaoDaPasta();
        }

        internal static void RemoverRegistro()
        {
            using (var k = Registry.CurrentUser.OpenSubKey(ChaveRun, true))
                if (k != null && k.GetValue(Chave) != null) k.DeleteValue(Chave);
            Registry.CurrentUser.DeleteSubKeyTree(ChaveUninstall, false);
            if (File.Exists(Atalho)) File.Delete(Atalho);
        }

        internal static void RemoverArquivos(bool apagarDados)
        {
            if (File.Exists(Exe)) Repetir(() => File.Delete(Exe));
            if (apagarDados && Directory.Exists(Dados)) Directory.Delete(Dados, true);
        }

        /// <summary>O desinstalador mora na pasta: ela some alguns segundos depois que ele fecha.</summary>
        internal static void AgendarRemocaoDaPasta()
        {
            string eu = Assembly.GetExecutingAssembly().Location;
            if (string.Equals(Path.GetDirectoryName(Path.GetFullPath(eu)), Path.GetFullPath(Pasta), StringComparison.OrdinalIgnoreCase))
                Process.Start(new ProcessStartInfo("cmd.exe", "/c ping 127.0.0.1 -n 3 > nul & rmdir /s /q \"" + Pasta + "\"")
                {
                    CreateNoWindow = true, UseShellExecute = false, WindowStyle = ProcessWindowStyle.Hidden,
                    WorkingDirectory = Path.GetTempPath(),
                });
            else if (Directory.Exists(Pasta))
                Repetir(() => Directory.Delete(Pasta, true));
        }

        private static void CriarAtalho()
        {
            var tipo = Type.GetTypeFromProgID("WScript.Shell");
            object shell = Activator.CreateInstance(tipo);
            object lnk = tipo.InvokeMember("CreateShortcut", BindingFlags.InvokeMethod, null, shell, new object[] { Atalho });
            var t = lnk.GetType();
            t.InvokeMember("TargetPath", BindingFlags.SetProperty, null, lnk, new object[] { Exe });
            t.InvokeMember("WorkingDirectory", BindingFlags.SetProperty, null, lnk, new object[] { Pasta });
            t.InvokeMember("IconLocation", BindingFlags.SetProperty, null, lnk, new object[] { Exe + ",0" });
            t.InvokeMember("Description", BindingFlags.SetProperty, null, lnk, new object[] { "Agente de inventário do Nexus (modo de teste)" });
            t.InvokeMember("Save", BindingFlags.InvokeMethod, null, lnk, null);
        }

        private static void Repetir(Action acao)
        {
            for (int i = 0; ; i++)
            {
                try { acao(); return; }
                catch (IOException) { if (i >= 12) throw; }
                catch (UnauthorizedAccessException) { if (i >= 12) throw; }
                Thread.Sleep(250);
            }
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
            app.Run(new JanelaInstalador(remover));
            return 0;
        }

        private static int Silencioso(string[] args, bool remover)
        {
            try
            {
                if (remover)
                {
                    Instalacao.Desinstalar(Tem(args, "purge"));
                    return 0;
                }
                string servidor = Opcao(args, "servidor"), codigo = Opcao(args, "codigo");
                if ((servidor == null) != (codigo == null)) return 2;
                Instalacao.Instalar(!Tem(args, "sem-inicializacao"));
                int r = servidor == null ? 0 : Instalacao.Vincular(servidor, codigo);
                Instalacao.AbrirAgente(false);
                return r == 0 || r == 3 ? r : 1;
            }
            catch (Exception) { return 1; }
        }
    }


    /// <summary>A janela do instalador, no visual de vidro do Nexus (mesmo molde do Peripheral Hub).</summary>
    internal sealed class JanelaInstalador : JanelaVidro
    {
        private readonly bool _remover;
        private readonly ContentControl _pagina = new ContentControl { Margin = new Thickness(34, 6, 8, 0) };
        private bool _removido;

        internal JanelaInstalador(bool remover)
            : base(remover ? "Desinstalar o Agente Nexus" : "Instalar o Agente Nexus", "AGENTE NEXUS", 940, 590, true)
        {
            _remover = remover;
            Corpo.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(380) });
            Corpo.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            Corpo.Children.Add(Vitrine());
            Grid.SetColumn(_pagina, 1);
            Corpo.Children.Add(_pagina);
            Closed += delegate { if (_removido) try { Instalacao.AgendarRemocaoDaPasta(); } catch (Exception) { } };
            Mostrar(remover ? PaginaRemover() : PaginaInicial());
        }

        private void Mostrar(UIElement conteudo)
        {
            _pagina.Content = conteudo;
            V.Entrar(_pagina);
        }

        // ================================================================ moldura

        /// <summary>Vitrine: o que o agente coleta, e o que ele não toca.</summary>
        private UIElement Vitrine()
        {
            var g = new Grid();
            var brilho = new System.Windows.Shapes.Ellipse
            {
                Width = 300, Height = 230, Margin = new Thickness(0, 30, 0, 0), IsHitTestVisible = false,
                HorizontalAlignment = HorizontalAlignment.Center, VerticalAlignment = VerticalAlignment.Top,
            };
            var luz = new RadialGradientBrush(Color.FromArgb(110, 255, 255, 255), Color.FromArgb(0, 11, 122, 75));
            luz.GradientStops.Insert(1, new GradientStop(Color.FromArgb(46, 11, 122, 75), 0.55));
            brilho.Fill = luz;
            g.Children.Add(brilho);

            var titulo = new StackPanel { Margin = new Thickness(26, 24, 26, 0), VerticalAlignment = VerticalAlignment.Top };
            titulo.Children.Add(V.Sobrelinha("O QUE O AGENTE FAZ"));
            titulo.Children.Add(V.Texto("Inventário automático para o Nexus", 17, "Text", FontWeights.SemiBold));
            g.Children.Add(titulo);

            var logo = V.Logo(104);
            logo.HorizontalAlignment = HorizontalAlignment.Center;
            logo.VerticalAlignment = VerticalAlignment.Top;
            logo.Margin = new Thickness(0, 100, 0, 0);
            logo.Effect = new DropShadowEffect { BlurRadius = 28, ShadowDepth = 8, Direction = 270, Opacity = 0.30, Color = Color.FromRgb(9, 48, 32) };
            g.Children.Add(logo);

            var lista = new StackPanel { Margin = new Thickness(26, 230, 26, 0), VerticalAlignment = VerticalAlignment.Top };
            lista.Children.Add(Item("\uE7F8", "Hardware", "Processador, memória, discos e placa-mãe"));
            lista.Children.Add(Item("\uE968", "Sistema e rede", "Versão do Windows, IP e endereço MAC"));
            lista.Children.Add(Item("\uE71D", "Programas instalados", "A lista que o próprio Windows mantém"));
            lista.Children.Add(Item("\uE77B", "Usuário conectado", "Quem está usando a máquina agora"));
            g.Children.Add(lista);

            var rodape = new DockPanel { Margin = new Thickness(26, 0, 26, 20), VerticalAlignment = VerticalAlignment.Bottom };
            var escudo = V.Glifo("\uEA18", 14, "AccentText");
            escudo.SetResourceReference(TextBlock.ForegroundProperty, "AccentText");
            escudo.Margin = new Thickness(0, 1, 9, 0);
            escudo.VerticalAlignment = VerticalAlignment.Top;
            DockPanel.SetDock(escudo, Dock.Left);
            rodape.Children.Add(escudo);
            rodape.Children.Add(new TextBlock
            {
                Text = "Não lê documentos, senhas nem histórico de navegação.", FontSize = 11.5,
                Foreground = V.Res("TextDim"), TextWrapping = TextWrapping.Wrap,
            });
            g.Children.Add(rodape);

            var cartao = Cartao(g, 0);
            cartao.ClipToBounds = true;
            return cartao;
        }

        private static UIElement Item(string glifo, string titulo, string legenda)
        {
            var linha = new DockPanel { Margin = new Thickness(0, 0, 0, 12) };
            var bola = new Border { Width = 34, Height = 34, CornerRadius = new CornerRadius(17), Margin = new Thickness(0, 0, 12, 0), Background = V.Res("Surface4") };
            var g = V.Glifo(glifo, 15, "AccentText");
            g.SetResourceReference(TextBlock.ForegroundProperty, "AccentText");
            g.HorizontalAlignment = HorizontalAlignment.Center;
            bola.Child = g;
            DockPanel.SetDock(bola, Dock.Left);
            linha.Children.Add(bola);
            var textos = new StackPanel { VerticalAlignment = VerticalAlignment.Center };
            textos.Children.Add(V.Texto(titulo, 13, "Text", FontWeights.SemiBold));
            textos.Children.Add(new TextBlock { Text = legenda, FontSize = 11.5, Foreground = V.Res("TextMute"), TextWrapping = TextWrapping.Wrap });
            linha.Children.Add(textos);
            return linha;
        }

        private static Grid GradePagina()
        {
            var g = new Grid();
            g.RowDefinitions.Add(new RowDefinition { Height = new GridLength(1, GridUnitType.Star) });
            g.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
            return g;
        }

        private static UIElement Botoes(params Button[] botoes)
        {
            var linha = new StackPanel { Orientation = Orientation.Horizontal, HorizontalAlignment = HorizontalAlignment.Right, Margin = new Thickness(0, 14, 0, 0) };
            foreach (var b in botoes) linha.Children.Add(b);
            Grid.SetRow(linha, 1);
            return linha;
        }

        // ================================================================ instalação

        private UIElement PaginaInicial()
        {
            var g = GradePagina();
            var s = new StackPanel();
            bool atualizar = Instalacao.Instalado;
            s.Children.Add(V.Sobrelinha((atualizar ? "ATUALIZAÇÃO" : "INSTALAÇÃO DE TESTE") + "  ·  VERSÃO " + Instalacao.Versao));
            s.Children.Add(V.Manchete(atualizar ? "Atualizar o\nAgente Nexus." : "Inventário desta\nmáquina, no Nexus.", 30));
            var corpo = V.Corpo("Instala só para você, sem administrador e sem serviço do Windows. "
                + "Ideal para testar antes de levar o MSI ao parque.");
            corpo.Margin = new Thickness(0, 0, 0, 16);
            s.Children.Add(corpo);

            var servidor = new TextBox();
            var codigo = new TextBox { CharacterCasing = CharacterCasing.Upper };
            var campos = new Grid { Margin = new Thickness(0, 10, 0, 0) };
            campos.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            campos.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(12) });
            campos.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(160) });
            campos.Children.Add(V.Campo("Endereço do Nexus", servidor));
            var campoCodigo = V.Campo("Código de instalação", codigo);
            Grid.SetColumn(campoCodigo, 2);
            campos.Children.Add(campoCodigo);
            var inicializacao = V.Chave("Iniciar com o Windows", "Abre na bandeja ao entrar e coleta o inventário em segundo plano.", true);

            var opcoes = new StackPanel();
            opcoes.Children.Add(V.Sobrelinha(atualizar ? "CONEXÃO  ·  EM BRANCO MANTÉM O VÍNCULO ATUAL" : "CONEXÃO COM O NEXUS  ·  OPCIONAL"));
            opcoes.Children.Add(campos);
            opcoes.Children.Add(V.Separador());
            opcoes.Children.Add(inicializacao);
            s.Children.Add(Cartao(opcoes, 18));

            var nota = new ContentControl();
            Action notaPadrao = () =>
            {
                nota.Content = Instalacao.AgenteMsiInstalado
                    ? V.Nota("O agente com serviço (MSI) também está instalado aqui: os dois enviariam o inventário desta máquina. "
                        + "Para um teste limpo, desinstale o MSI antes.", "aviso")
                    : Instalacao.AgenteAberto ? V.Nota("O agente aberto será fechado durante a instalação e reaberto no final.", "info") : null;
            };
            notaPadrao();
            s.Children.Add(nota);
            g.Children.Add(s);

            var cancelar = V.Fantasma("Cancelar");
            cancelar.Click += delegate { Close(); };
            var instalar = V.Primario(atualizar ? "Atualizar" : "Instalar", "\uE896");
            instalar.IsDefault = true;
            instalar.Click += delegate
            {
                string url = servidor.Text.Trim().TrimEnd('/'), cod = codigo.Text.Trim();
                string erro = null;
                Uri endereco;
                if (url.Length > 0 || cod.Length > 0)
                {
                    if (!Uri.TryCreate(url, UriKind.Absolute, out endereco) || (endereco.Scheme != Uri.UriSchemeHttp && endereco.Scheme != Uri.UriSchemeHttps))
                        erro = "Informe o endereço completo do Nexus, começando com https:// (ou deixe os dois campos em branco).";
                    else if (cod.Length < 4)
                        erro = "Informe o código de instalação gerado no Nexus, em Administração › Agente Nexus.";
                }
                if (erro != null) { nota.Content = V.Nota(erro, "erro"); return; }
                Instalar(url.Length > 0 ? url : null, cod, inicializacao.IsChecked == true);
            };
            g.Children.Add(Botoes(cancelar, instalar));
            Loaded += delegate { if (_pagina.Content == g) servidor.Focus(); };
            return g;
        }

        private sealed class Etapa
        {
            public readonly string Rotulo;
            public readonly Action Trabalho;
            public TextBlock Icone, Texto;
            public Etapa(string rotulo, Action trabalho) { Rotulo = rotulo; Trabalho = trabalho; }
        }

        private UIElement PaginaProgresso(string sobrelinha, string manchete, List<Etapa> etapas, out Border barra, out TextBlock status)
        {
            var s = new StackPanel();
            s.Children.Add(V.Sobrelinha(sobrelinha));
            s.Children.Add(V.Manchete(manchete, 30));
            var trilho = new Border { Height = 10, CornerRadius = new CornerRadius(5), Background = V.Res("Surface4"), Margin = new Thickness(0, 10, 0, 10) };
            barra = new Border { CornerRadius = new CornerRadius(5), HorizontalAlignment = HorizontalAlignment.Left, Width = 0 };
            barra.SetResourceReference(Border.BackgroundProperty, "Accent");
            trilho.Child = barra;
            s.Children.Add(trilho);
            status = new TextBlock { FontSize = 12.5, Foreground = V.Res("TextDim"), Margin = new Thickness(0, 0, 0, 16) };
            s.Children.Add(status);
            var lista = new StackPanel();
            foreach (var e in etapas)
            {
                var linha = new StackPanel { Orientation = Orientation.Horizontal, Margin = new Thickness(0, 5, 0, 5) };
                e.Icone = V.Glifo("\uEA3A", 14, "TextMute");
                e.Icone.Width = 26;
                e.Texto = new TextBlock { Text = e.Rotulo, FontSize = 13.5, Foreground = V.Res("TextMute"), VerticalAlignment = VerticalAlignment.Center };
                linha.Children.Add(e.Icone);
                linha.Children.Add(e.Texto);
                lista.Children.Add(linha);
            }
            s.Children.Add(Cartao(lista, 18));
            return s;
        }

        private static void Marcar(Etapa e, bool feita, TextBlock status)
        {
            e.Icone.Text = feita ? "\uE73E" : "\uE895";
            e.Icone.SetResourceReference(TextBlock.ForegroundProperty, feita ? "Good" : "AccentText");
            e.Texto.Foreground = V.Res(feita ? "TextDim" : "Text");
            e.Texto.FontWeight = feita ? FontWeights.Normal : FontWeights.SemiBold;
            if (!feita) status.Text = e.Rotulo + "…";
        }

        private void Executar(List<Etapa> etapas, string sobrelinha, string manchete, Action concluido)
        {
            Border barra;
            TextBlock status;
            Mostrar(PaginaProgresso(sobrelinha, manchete, etapas, out barra, out status));
            Ocupada = true;
            var trilho = (Border)barra.Parent;
            Action<int, bool> marcar = (i, feita) =>
            {
                Marcar(etapas[i], feita, status);
                double fracao = (i + (feita ? 1.0 : 0.35)) / etapas.Count;
                barra.BeginAnimation(WidthProperty, new System.Windows.Media.Animation.DoubleAnimation(
                    fracao * Math.Max(1, trilho.ActualWidth), TimeSpan.FromMilliseconds(380))
                {
                    EasingFunction = new System.Windows.Media.Animation.CubicEase { EasingMode = System.Windows.Media.Animation.EasingMode.EaseOut },
                });
            };
            Task.Run(() =>
            {
                Exception erro = null;
                for (int i = 0; i < etapas.Count && erro == null; i++)
                {
                    int n = i;
                    Dispatcher.Invoke(new Action(() => marcar(n, false)));
                    var relogio = Stopwatch.StartNew();
                    try { etapas[i].Trabalho(); }
                    catch (Exception ex) { erro = ex; break; }
                    int resto = 420 - (int)relogio.ElapsedMilliseconds;
                    if (resto > 0) Thread.Sleep(resto);
                    Dispatcher.Invoke(new Action(() => marcar(n, true)));
                }
                Thread.Sleep(350);
                Dispatcher.Invoke(new Action(() =>
                {
                    Ocupada = false;
                    if (erro != null) Mostrar(PaginaErro(erro));
                    else concluido();
                }));
            });
        }

        private void Instalar(string servidor, string codigo, bool inicializacao)
        {
            int vinculo = -1;
            var etapas = new List<Etapa>
            {
                new Etapa("Fechando o agente aberto", Instalacao.FecharAgente),
                new Etapa("Copiando arquivos", Instalacao.CopiarArquivos),
                new Etapa("Registrando no Windows" + (inicializacao ? " e na inicialização" : ""), () => Instalacao.Registrar(inicializacao)),
            };
            if (servidor != null)
                etapas.Add(new Etapa("Conectando ao Nexus e enviando o primeiro inventário", () => vinculo = Instalacao.Vincular(servidor, codigo)));
            etapas.Add(new Etapa("Iniciando o agente na bandeja", () => Instalacao.AbrirAgente(false)));
            Executar(etapas, "INSTALANDO", "Instalando o\nAgente Nexus…", () => Mostrar(PaginaConcluida(vinculo)));
        }

        private UIElement PaginaConcluida(int vinculo)
        {
            var g = GradePagina();
            var s = new StackPanel();
            var selo = V.Selo("\uE73E", "Accent", 64, true);
            selo.Margin = new Thickness(0, 4, 0, 18);
            s.Children.Add(selo);
            s.Children.Add(V.Sobrelinha("CONCLUÍDO"));
            s.Children.Add(V.Manchete("Tudo pronto!", 30));
            string texto = vinculo == 0
                ? "A máquina foi vinculada e o primeiro inventário já está no Nexus. O agente fica na bandeja, ao lado do relógio."
                : "O agente está na bandeja, ao lado do relógio. Para vincular, abra a janela dele e informe o endereço e o código do Nexus.";
            var corpo = V.Corpo(texto);
            corpo.Margin = new Thickness(0, 0, 0, 16);
            s.Children.Add(corpo);
            var abrir = V.Chave("Abrir a janela do agente agora", null, true);
            var info = new StackPanel();
            info.Children.Add(abrir);
            info.Children.Add(new TextBlock
            {
                Text = Instalacao.Pasta, FontSize = 11.5, Foreground = V.Res("TextMute"), TextTrimming = TextTrimming.CharacterEllipsis,
                Margin = new Thickness(0, 4, 0, 0), ToolTip = Instalacao.Pasta,
            });
            s.Children.Add(Cartao(info, 18));
            if (vinculo == 3)
                s.Children.Add(V.Nota("O Nexus não respondeu agora. O vínculo ficou pendente e o agente tenta de novo sozinho.", "aviso"));
            else if (vinculo > 0)
                s.Children.Add(V.Nota("O Nexus não aceitou o vínculo (código usado, vencido ou endereço errado). "
                    + "Gere um código novo e use \"Configurar conexão\" na janela do agente.", "erro"));
            g.Children.Add(s);

            var concluir = V.Primario("Concluir", null);
            concluir.IsDefault = true;
            concluir.Click += delegate
            {
                if (abrir.IsChecked == true) try { Instalacao.AbrirAgente(true); } catch (Exception) { }
                Close();
            };
            g.Children.Add(Botoes(concluir));
            return g;
        }

        private UIElement PaginaErro(Exception erro)
        {
            var g = GradePagina();
            var s = new StackPanel();
            var selo = V.Selo("\uE7BA", "Danger", 60, true);
            selo.Margin = new Thickness(0, 4, 0, 18);
            s.Children.Add(selo);
            s.Children.Add(V.Sobrelinha("ALGO DEU ERRADO"));
            s.Children.Add(V.Manchete("Não foi possível\nconcluir.", 30));
            s.Children.Add(Cartao(new TextBlock { Text = erro.Message, FontSize = 12.5, Foreground = V.Res("TextDim"), TextWrapping = TextWrapping.Wrap }, 18));
            g.Children.Add(s);
            var fechar = V.Fantasma("Fechar");
            fechar.Click += delegate { Close(); };
            var denovo = V.Primario("Tentar de novo", "\uE72C");
            denovo.Click += delegate { Mostrar(_remover ? PaginaRemover() : PaginaInicial()); };
            g.Children.Add(Botoes(fechar, denovo));
            return g;
        }

        // ================================================================ desinstalação

        private UIElement PaginaRemover()
        {
            var g = GradePagina();
            var s = new StackPanel();
            s.Children.Add(V.Sobrelinha("DESINSTALAÇÃO  ·  VERSÃO " + Instalacao.Versao));
            s.Children.Add(V.Manchete("Remover o\nAgente Nexus?", 30));
            var corpo = V.Corpo("O atalho, a inicialização com o Windows e os arquivos do programa serão apagados. "
                + "A coleta desta máquina para até você instalar de novo.");
            corpo.Margin = new Thickness(0, 0, 0, 16);
            s.Children.Add(corpo);
            var dados = V.Chave("Apagar também o vínculo com o Nexus", "Deixe desligado se pretende instalar de novo nesta máquina.", false);
            var caixa = new StackPanel();
            caixa.Children.Add(dados);
            caixa.Children.Add(new TextBlock
            {
                Text = Instalacao.Pasta, FontSize = 11.5, Foreground = V.Res("TextMute"), TextTrimming = TextTrimming.CharacterEllipsis,
                Margin = new Thickness(0, 6, 0, 0), ToolTip = Instalacao.Pasta,
            });
            s.Children.Add(Cartao(caixa, 18));
            if (Instalacao.AgenteAberto) s.Children.Add(V.Nota("O agente aberto será fechado.", "info"));
            g.Children.Add(s);

            var cancelar = V.Fantasma("Cancelar");
            cancelar.Click += delegate { Close(); };
            var remover = V.Primario("Desinstalar", "\uE74D");
            remover.Background = V.Res("Danger");
            remover.Click += delegate { Remover(dados.IsChecked == true); };
            g.Children.Add(Botoes(cancelar, remover));
            return g;
        }

        private void Remover(bool apagarDados)
        {
            var etapas = new List<Etapa>
            {
                new Etapa("Fechando o agente", Instalacao.FecharAgente),
                new Etapa("Removendo atalho e registro", Instalacao.RemoverRegistro),
                new Etapa(apagarDados ? "Apagando o programa e o vínculo" : "Apagando os arquivos do programa", () => Instalacao.RemoverArquivos(apagarDados)),
            };
            Executar(etapas, "DESINSTALANDO", "Removendo o\nAgente Nexus…", () =>
            {
                _removido = true;
                Mostrar(PaginaRemovido());
            });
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
                    new Etapa("Fechando o agente aberto", null), new Etapa("Copiando arquivos", null),
                    new Etapa("Registrando no Windows e na inicialização", null),
                    new Etapa("Conectando ao Nexus e enviando o primeiro inventário", null), new Etapa("Iniciando o agente na bandeja", null),
                };
                _pagina.Content = PaginaProgresso("INSTALANDO", "Instalando o\nAgente Nexus…", etapas, out barra, out status);
                for (int i = 0; i < 3; i++) Marcar(etapas[i], true, status);
                Marcar(etapas[3], false, status);
                barra.Width = 250;
            }
            else if (pagina == "concluido") _pagina.Content = PaginaConcluida(0);
            else if (pagina == "erro") _pagina.Content = PaginaErro(new IOException("Exemplo de mensagem de erro."));
            else if (pagina == "removido") _pagina.Content = PaginaRemovido();
        }
    }
}
