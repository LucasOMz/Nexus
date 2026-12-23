// =====================================================================
// Visual de vidro líquido do Agente Nexus (agente e instalador de teste)
// =====================================================================
//
// Mesmo desenho do Peripheral Hub, na paleta do Nexus: um fundo verde
// "líquido" e painéis de vidro fosco que mostram, desfocado, exatamente o
// pedaço do fundo que fica atrás deles. O tema (cores, botões, chaves,
// campos) está em Ui\Tema.xaml, embutido no .exe como "Nexus.Tema.xaml".
//
// Só WPF do .NET Framework 4.x: nada a instalar e nada além do que o
// próprio Windows já traz.
// =====================================================================

using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Interop;
using System.Windows.Markup;
using System.Windows.Media;
using System.Windows.Media.Animation;
using System.Windows.Media.Effects;
using System.Windows.Media.Imaging;
using System.Windows.Shell;
using System.Windows.Threading;

namespace Nexus.Vidro
{
    /// <summary>Fundo "líquido": degradê verde-menta com manchas de luz suaves.</summary>
    public sealed class FundoLiquido : FrameworkElement
    {
        protected override void OnRender(DrawingContext dc)
        {
            Pintar(dc, ActualWidth, ActualHeight);
        }

        public static void Pintar(DrawingContext dc, double w, double h)
        {
            if (w < 1 || h < 1) return;
            const double sobra = 160;
            var area = new Rect(-sobra, -sobra, w + 2 * sobra, h + 2 * sobra);
            var base_ = new LinearGradientBrush
            {
                MappingMode = BrushMappingMode.Absolute, StartPoint = new Point(0, 0), EndPoint = new Point(w, h),
                GradientStops = new GradientStopCollection
                {
                    new GradientStop(Color.FromRgb(0xDD, 0xFC, 0xEC), 0),
                    new GradientStop(Color.FromRgb(0xA6, 0xEE, 0xCB), 0.32),
                    new GradientStop(Color.FromRgb(0x5C, 0xC6, 0x9A), 0.66),
                    new GradientStop(Color.FromRgb(0x1E, 0x86, 0x5E), 1),
                },
            };
            base_.Freeze();
            dc.DrawRectangle(base_, null, area);

            double m = Math.Max(w, h);
            Mancha(dc, new Point(w * 0.10, h * 0.06), m * 0.36, m * 0.30, Color.FromRgb(0xF4, 0xFF, 0xF8), 230);
            Mancha(dc, new Point(w * 0.42, h * 0.92), m * 0.34, m * 0.20, Color.FromRgb(0xB4, 0xF7, 0xD3), 150);
            Mancha(dc, new Point(w * 0.98, h * 0.88), m * 0.42, m * 0.34, Color.FromRgb(0x12, 0x5E, 0x44), 170);
            Mancha(dc, new Point(w * 0.80, h * 0.30), m * 0.26, m * 0.22, Color.FromRgb(0x7E, 0xDB, 0xAE), 95);
            Mancha(dc, new Point(w * 0.58, h * 0.48), m * 0.20, m * 0.12, Color.FromRgb(0xE0, 0xFF, 0xEE), 70);
        }

        private static void Mancha(DrawingContext dc, Point c, double rx, double ry, Color cor, byte alfa)
        {
            var b = new RadialGradientBrush
            {
                GradientStops = new GradientStopCollection
                {
                    new GradientStop(Color.FromArgb(alfa, cor.R, cor.G, cor.B), 0),
                    new GradientStop(Color.FromArgb((byte)(alfa * 0.75), cor.R, cor.G, cor.B), 0.45),
                    new GradientStop(Color.FromArgb(0, cor.R, cor.G, cor.B), 1),
                },
            };
            b.Freeze();
            dc.DrawEllipse(b, null, c, rx, ry);
        }
    }

    /// <summary>
    /// Vidro fosco de uma janela: uma cópia desfocada e clareada do fundo,
    /// em baixa resolução; cada painel mostra o pedaço que fica atrás dele.
    /// </summary>
    public sealed class Fosco
    {
        private const double Escala = 0.25;
        private readonly FrameworkElement _raiz;
        private readonly List<WeakReference> _paineis = new List<WeakReference>();
        private readonly DispatcherTimer _refazer = new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(90) };
        private BitmapSource _imagem;

        public Fosco(FrameworkElement raiz)
        {
            _raiz = raiz;
            _refazer.Tick += delegate { _refazer.Stop(); Refazer(); };
            raiz.SizeChanged += delegate { _refazer.Stop(); _refazer.Start(); };
            raiz.LayoutUpdated += delegate { Sincronizar(false); };
        }

        /// <summary>Gera a imagem agora (usado antes de capturar a janela).</summary>
        public void Refazer()
        {
            double w = _raiz.ActualWidth, h = _raiz.ActualHeight;
            if (w < 10 || h < 10) return;
            var host = new Grid { Width = w, Height = h, ClipToBounds = true };
            host.Children.Add(new Border
            {
                Child = new FundoLiquido(),
                Effect = new BlurEffect { Radius = 70, KernelType = KernelType.Gaussian, RenderingBias = RenderingBias.Performance },
            });
            host.Children.Add(new Border { Background = new SolidColorBrush(Color.FromArgb(105, 255, 255, 255)) });
            host.Measure(new Size(w, h));
            host.Arrange(new Rect(0, 0, w, h));
            var bmp = new RenderTargetBitmap(Math.Max(1, (int)(w * Escala)), Math.Max(1, (int)(h * Escala)),
                96 * Escala, 96 * Escala, PixelFormats.Pbgra32);
            bmp.Render(host);
            bmp.Freeze();
            _imagem = bmp;
            Sincronizar(true);
        }

        /// <summary>Transforma a borda em painel de vidro fosco.</summary>
        public T Aplicar<T>(T painel) where T : Border
        {
            painel.Background = new ImageBrush { ViewboxUnits = BrushMappingMode.Absolute, Stretch = Stretch.Fill, ImageSource = _imagem };
            _paineis.Add(new WeakReference(painel));
            return painel;
        }

        private void Sincronizar(bool forcar)
        {
            for (int i = _paineis.Count - 1; i >= 0; i--)
            {
                var b = _paineis[i].Target as Border;
                if (b == null) { _paineis.RemoveAt(i); continue; }
                var pincel = b.Background as ImageBrush;
                if (pincel == null || _imagem == null) continue;
                if (pincel.ImageSource != _imagem) pincel.ImageSource = _imagem;
                if (!b.IsVisible || b.ActualWidth < 1 || !_raiz.IsAncestorOf(b)) continue;
                Rect r;
                try { r = b.TransformToAncestor(_raiz).TransformBounds(new Rect(0, 0, b.ActualWidth, b.ActualHeight)); }
                catch (InvalidOperationException) { continue; }
                if (forcar || pincel.Viewbox != r) pincel.Viewbox = r;
            }
        }
    }

    /// <summary>Peças prontas do tema: textos, ícones, botões, chaves e campos.</summary>
    public static class V
    {
        /// <summary>Carrega o tema embutido no .exe para dentro dos recursos da aplicação.</summary>
        public static void CarregarTema(Application app)
        {
            using (var s = Assembly.GetExecutingAssembly().GetManifestResourceStream("Nexus.Tema.xaml"))
                app.Resources.MergedDictionaries.Add((ResourceDictionary)XamlReader.Load(s));
        }

        public static Brush Res(string chave) { return (Brush)Application.Current.Resources[chave]; }
        public static Style Estilo(string chave) { return (Style)Application.Current.Resources[chave]; }
        public static FontFamily Fonte(string chave) { return (FontFamily)Application.Current.Resources[chave]; }

        public static TextBlock Texto(string texto, double tamanho, string cor, FontWeight peso)
        {
            return new TextBlock { Text = texto, FontSize = tamanho, Foreground = Res(cor), FontWeight = peso, TextWrapping = TextWrapping.Wrap };
        }

        public static TextBlock Corpo(string texto)
        {
            return new TextBlock { Text = texto, FontSize = 13.5, Foreground = Res("TextDim"), TextWrapping = TextWrapping.Wrap, LineHeight = 20 };
        }

        public static TextBlock Glifo(string glifo, double tamanho, string cor)
        {
            return new TextBlock
            {
                Text = glifo, FontSize = tamanho, FontFamily = Fonte("IconFont"), Foreground = Res(cor),
                VerticalAlignment = VerticalAlignment.Center,
            };
        }

        public static TextBlock Sobrelinha(string texto)
        {
            return new TextBlock { Text = texto, Style = Estilo("Overline") };
        }

        public static TextBlock Manchete(string texto, double tamanho)
        {
            return new TextBlock
            {
                Text = texto, FontSize = tamanho, FontWeight = FontWeights.Bold, FontFamily = Fonte("DisplayFont"),
                Foreground = Res("Text"), TextWrapping = TextWrapping.Wrap, Margin = new Thickness(0, 6, 0, 10),
                LineHeight = Math.Round(tamanho * 1.19),
            };
        }

        public static CheckBox Chave(string titulo, string legenda, bool ligada)
        {
            var pilha = new StackPanel();
            pilha.Children.Add(Texto(titulo, 13.5, "Text", FontWeights.SemiBold));
            if (legenda != null)
                pilha.Children.Add(new TextBlock
                {
                    Text = legenda, FontSize = 11.5, Foreground = Res("TextMute"), TextWrapping = TextWrapping.Wrap,
                    Margin = new Thickness(0, 2, 0, 0),
                });
            return new CheckBox { Style = Estilo("Switch"), Content = pilha, IsChecked = ligada, Margin = new Thickness(0, 6, 0, 6) };
        }

        public static Button Primario(string texto, string glifo)
        {
            var linha = new StackPanel { Orientation = Orientation.Horizontal };
            if (glifo != null)
            {
                var g = Glifo(glifo, 13, "AccentInk");
                g.Margin = new Thickness(0, 0, 8, 0);
                g.SetResourceReference(TextBlock.ForegroundProperty, "AccentInk");
                linha.Children.Add(g);
            }
            linha.Children.Add(new TextBlock { Text = texto, FontSize = 14, FontWeight = FontWeights.SemiBold, VerticalAlignment = VerticalAlignment.Center });
            return new Button
            {
                Style = Estilo("Primary"), Content = linha, Padding = new Thickness(24, 12, 24, 12), MinWidth = 140, Cursor = Cursors.Hand,
            };
        }

        /// <summary>Troca o texto de um botão criado por <see cref="Primario"/>.</summary>
        public static void TextoDoBotao(Button botao, string texto)
        {
            var linha = botao.Content as StackPanel;
            if (linha != null && linha.Children.Count > 0) ((TextBlock)linha.Children[linha.Children.Count - 1]).Text = texto;
            else botao.Content = texto;
        }

        public static Button Fantasma(string texto)
        {
            return new Button
            {
                Style = Estilo("Ghost"), Content = texto, FontSize = 13.5, Padding = new Thickness(18, 11, 18, 11),
                Margin = new Thickness(0, 0, 10, 0), Cursor = Cursors.Hand,
            };
        }

        /// <summary>Botão de vidro, para ações secundárias.</summary>
        public static Button Secundario(string texto, string glifo)
        {
            var b = Primario(texto, glifo);
            b.ClearValue(FrameworkElement.StyleProperty); // volta ao estilo padrão de botão do tema
            b.Padding = new Thickness(18, 11, 18, 11);
            b.MinWidth = 0;
            var g = ((StackPanel)b.Content).Children.OfType<TextBlock>().FirstOrDefault();
            if (glifo != null && g != null) g.SetResourceReference(TextBlock.ForegroundProperty, "AccentText");
            return b;
        }

        public static UIElement Separador()
        {
            return new Border { Height = 1, Background = Res("Line"), Margin = new Thickness(0, 10, 0, 8) };
        }

        /// <summary>Nota com ícone: tipo "info", "aviso", "erro" ou "ok".</summary>
        public static DockPanel Nota(string texto, string tipo)
        {
            var linha = new DockPanel { Margin = new Thickness(4, 14, 0, 0) };
            string glifo = tipo == "aviso" ? "\uE7BA" : tipo == "erro" ? "\uEA39" : tipo == "ok" ? "\uE930" : "\uE946";
            string cor = tipo == "aviso" ? "Warn" : tipo == "erro" ? "Danger" : tipo == "ok" ? "Good" : "AccentText";
            var icone = Glifo(glifo, 14, cor);
            icone.VerticalAlignment = VerticalAlignment.Top;
            icone.Margin = new Thickness(0, 2, 10, 0);
            if (cor == "AccentText") icone.SetResourceReference(TextBlock.ForegroundProperty, "AccentText");
            DockPanel.SetDock(icone, Dock.Left);
            linha.Children.Add(icone);
            linha.Children.Add(new TextBlock { Text = texto, FontSize = 12.5, Foreground = Res("TextDim"), TextWrapping = TextWrapping.Wrap });
            return linha;
        }

        /// <summary>Rótulo pequeno em cima de um campo de texto.</summary>
        public static StackPanel Campo(string rotulo, Control caixa)
        {
            var pilha = new StackPanel();
            pilha.Children.Add(new TextBlock
            {
                Text = rotulo, FontSize = 12, FontWeight = FontWeights.SemiBold, Foreground = Res("TextDim"), Margin = new Thickness(2, 0, 0, 6),
            });
            System.Windows.Automation.AutomationProperties.SetName(caixa, rotulo);
            pilha.Children.Add(caixa);
            return pilha;
        }

        /// <summary>Logo do Nexus (recurso "Nexus.png" do .exe).</summary>
        public static Image Logo(double tamanho)
        {
            var img = new Image { Source = Imagem("Nexus.png"), Width = tamanho, Height = tamanho, Stretch = Stretch.Uniform };
            RenderOptions.SetBitmapScalingMode(img, BitmapScalingMode.HighQuality);
            return img;
        }

        public static BitmapSource Imagem(string recurso)
        {
            var s = Assembly.GetExecutingAssembly().GetManifestResourceStream(recurso);
            if (s == null) return null;
            var bmp = new BitmapImage();
            bmp.BeginInit();
            bmp.StreamSource = s;
            bmp.CacheOption = BitmapCacheOption.OnLoad;
            bmp.EndInit();
            bmp.Freeze();
            return bmp;
        }

        public static ImageSource IconeJanela()
        {
            try
            {
                using (var s = Assembly.GetExecutingAssembly().GetManifestResourceStream("Nexus.ico"))
                {
                    var dec = new IconBitmapDecoder(s, BitmapCreateOptions.None, BitmapCacheOption.OnLoad);
                    return dec.Frames.OrderByDescending(f => f.PixelWidth).First();
                }
            }
            catch (Exception) { return null; }
        }

        /// <summary>Entrada suave de um conteúdo novo (desliza da direita e aparece).</summary>
        public static void Entrar(FrameworkElement el)
        {
            var t = new TranslateTransform(18, 0);
            el.RenderTransform = t;
            var suave = new CubicEase { EasingMode = EasingMode.EaseOut };
            t.BeginAnimation(TranslateTransform.XProperty, new DoubleAnimation(18, 0, TimeSpan.FromMilliseconds(320)) { EasingFunction = suave });
            el.BeginAnimation(UIElement.OpacityProperty, new DoubleAnimation(0, 1, TimeSpan.FromMilliseconds(260)));
        }

        /// <summary>Selo redondo com um ícone, que "salta" ao aparecer.</summary>
        public static Border Selo(string glifo, string cor, double tamanho, bool animar)
        {
            var selo = new Border
            {
                Width = tamanho, Height = tamanho, CornerRadius = new CornerRadius(tamanho / 2),
                HorizontalAlignment = HorizontalAlignment.Left, VerticalAlignment = VerticalAlignment.Top,
            };
            selo.SetResourceReference(Border.BackgroundProperty, cor);
            var g = Glifo(glifo, Math.Round(tamanho * 0.44), "AccentInk");
            g.HorizontalAlignment = HorizontalAlignment.Center;
            g.Foreground = Brushes.White;
            selo.Child = g;
            if (animar)
            {
                selo.RenderTransformOrigin = new Point(0.5, 0.5);
                var escala = new ScaleTransform(0.6, 0.6);
                selo.RenderTransform = escala;
                var pulo = new DoubleAnimation(0.6, 1, TimeSpan.FromMilliseconds(420))
                {
                    EasingFunction = new BackEase { Amplitude = 0.5, EasingMode = EasingMode.EaseOut },
                };
                escala.BeginAnimation(ScaleTransform.ScaleXProperty, pulo);
                escala.BeginAnimation(ScaleTransform.ScaleYProperty, pulo);
            }
            return selo;
        }
    }

    /// <summary>
    /// Janela sem moldura do Windows: fundo líquido, barra com o logo e os
    /// botões de minimizar e fechar em vidro, cantos arredondados (Windows 11).
    /// O conteúdo vai em <see cref="Corpo"/>.
    /// </summary>
    public class JanelaVidro : Window
    {
        protected readonly Grid Raiz = new Grid();
        protected readonly Grid Corpo = new Grid { Margin = new Thickness(0, 16, 0, 0) };
        /// <summary>Espaço na barra de cima, à esquerda dos botões da janela.</summary>
        protected readonly StackPanel Barra = new StackPanel { Orientation = Orientation.Horizontal, VerticalAlignment = VerticalAlignment.Center };
        public readonly Fosco Fosco;
        /// <summary>Enquanto verdadeiro, a janela não fecha (instalando, conectando…).</summary>
        public bool Ocupada;

        [DllImport("dwmapi.dll")]
        private static extern int DwmSetWindowAttribute(IntPtr hwnd, int atributo, ref int valor, int tamanho);

        /// <param name="altura">double.NaN: a altura acompanha o conteúdo.</param>
        public JanelaVidro(string titulo, string marca, double largura, double altura, bool minimizar)
        {
            Title = titulo;
            Width = largura;
            if (double.IsNaN(altura)) SizeToContent = SizeToContent.Height;
            else Height = altura;
            ResizeMode = minimizar ? ResizeMode.CanMinimize : ResizeMode.NoResize;
            WindowStartupLocation = WindowStartupLocation.CenterScreen;
            Background = V.Res("Bg");
            FontFamily = V.Fonte("UiFont");
            Foreground = V.Res("Text");
            UseLayoutRounding = true;
            TextOptions.SetTextFormattingMode(this, TextFormattingMode.Display);
            var icone = V.IconeJanela();
            if (icone != null) Icon = icone;
            WindowChrome.SetWindowChrome(this, new WindowChrome
            {
                CaptionHeight = 64, GlassFrameThickness = new Thickness(0), ResizeBorderThickness = new Thickness(0),
                CornerRadius = new CornerRadius(0), UseAeroCaptionButtons = false,
            });
            SourceInitialized += delegate
            {
                int redondo = 2; // DWMWA_WINDOW_CORNER_PREFERENCE = arredondado
                try { DwmSetWindowAttribute(new WindowInteropHelper(this).Handle, 33, ref redondo, 4); }
                catch (Exception) { }
            };
            Closing += (s, e) => { if (Ocupada) e.Cancel = true; };

            Raiz.Children.Add(new FundoLiquido());
            Fosco = new Fosco(Raiz);
            var layout = new Grid { Margin = new Thickness(22, 16, 22, 22) };
            layout.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
            layout.RowDefinitions.Add(new RowDefinition { Height = new GridLength(1, GridUnitType.Star) });
            layout.Children.Add(BarraDeCima(marca, minimizar));
            Grid.SetRow(Corpo, 1);
            layout.Children.Add(Corpo);
            Raiz.Children.Add(layout);
            Content = Raiz;
        }

        private UIElement BarraDeCima(string marca, bool minimizar)
        {
            var barra = new Grid();
            var linha = new StackPanel { Orientation = Orientation.Horizontal };
            var logo = V.Logo(30);
            logo.Margin = new Thickness(0, 0, 10, 0);
            linha.Children.Add(logo);
            linha.Children.Add(new TextBlock
            {
                Text = marca, FontWeight = FontWeights.Bold, FontSize = 13, VerticalAlignment = VerticalAlignment.Center, Foreground = V.Res("Text"),
            });
            var pilula = Cartao(linha, 0);
            pilula.CornerRadius = new CornerRadius(22);
            pilula.Padding = new Thickness(7, 7, 18, 7);
            pilula.HorizontalAlignment = HorizontalAlignment.Left;
            barra.Children.Add(pilula);

            var direita = new StackPanel { Orientation = Orientation.Horizontal, HorizontalAlignment = HorizontalAlignment.Right };
            direita.Children.Add(Barra);
            if (minimizar)
            {
                var min = new Button { Style = V.Estilo("CaptionBtn"), Content = "\uE921", ToolTip = "Minimizar" };
                min.Click += delegate { WindowState = WindowState.Minimized; };
                WindowChrome.SetIsHitTestVisibleInChrome(min, true);
                direita.Children.Add(min);
            }
            var fechar = new Button { Style = V.Estilo("CaptionClose"), Content = "\uE8BB", ToolTip = "Fechar" };
            fechar.Click += delegate { Close(); };
            WindowChrome.SetIsHitTestVisibleInChrome(fechar, true);
            direita.Children.Add(fechar);
            barra.Children.Add(direita);
            return barra;
        }

        /// <summary>Painel de vidro fosco com borda clara.</summary>
        public Border Cartao(UIElement filho, double espaco)
        {
            var b = new Border
            {
                CornerRadius = new CornerRadius(20), BorderBrush = V.Res("GlassEdge"), BorderThickness = new Thickness(1.2),
                Padding = new Thickness(espaco), Child = filho, SnapsToDevicePixels = true,
            };
            return Fosco.Aplicar(b);
        }

        /// <summary>Elemento que deve continuar clicável dentro da barra de título.</summary>
        protected static T NaBarra<T>(T el) where T : UIElement
        {
            WindowChrome.SetIsHitTestVisibleInChrome(el, true);
            return el;
        }

        /// <summary>Ferramenta de desenvolvimento: salva a janela como PNG.</summary>
        public void SalvarImagem(string arquivo)
        {
            Fosco.Refazer();
            UpdateLayout();
            var bmp = new RenderTargetBitmap((int)Raiz.ActualWidth, (int)Raiz.ActualHeight, 96, 96, PixelFormats.Pbgra32);
            bmp.Render(Raiz);
            var png = new PngBitmapEncoder();
            png.Frames.Add(BitmapFrame.Create(bmp));
            using (var f = File.Create(arquivo)) png.Save(f);
        }
    }

    /// <summary>Caixa de mensagem no mesmo visual (substitui o MessageBox do Windows).</summary>
    public sealed class Mensagem : JanelaVidro
    {
        private bool _sim;

        private Mensagem(string sobrelinha, string titulo, string texto, string tipo, string botaoSim, string botaoNao)
            : base(titulo.Replace("\n", " "), "AGENTE NEXUS", 500, double.NaN, false)
        {
            ShowInTaskbar = Owner == null;
            var pilha = new StackPanel { Margin = new Thickness(6, 4, 6, 0) };
            string glifo = tipo == "aviso" ? "\uE7BA" : tipo == "erro" ? "\uEA39" : tipo == "ok" ? "\uE73E" : "\uE9CE";
            string cor = tipo == "aviso" ? "Warn" : tipo == "erro" ? "Danger" : tipo == "ok" ? "Good" : "Accent";
            pilha.Children.Add(V.Selo(glifo, cor, 52, true));
            var s = V.Sobrelinha(sobrelinha);
            s.Margin = new Thickness(0, 16, 0, 0);
            pilha.Children.Add(s);
            pilha.Children.Add(V.Manchete(titulo, 24));
            pilha.Children.Add(V.Corpo(texto));

            var botoes = new StackPanel { Orientation = Orientation.Horizontal, HorizontalAlignment = HorizontalAlignment.Right, Margin = new Thickness(0, 22, 0, 0) };
            if (botaoNao != null)
            {
                var nao = V.Fantasma(botaoNao);
                nao.IsCancel = true;
                nao.Click += delegate { Close(); };
                botoes.Children.Add(nao);
            }
            var sim = V.Primario(botaoSim, null);
            sim.IsDefault = true;
            if (botaoNao == null) sim.IsCancel = true;
            if (tipo == "perigo") { sim.Background = V.Res("Danger"); }
            sim.Click += delegate { _sim = true; Close(); };
            botoes.Children.Add(sim);
            pilha.Children.Add(botoes);
            Corpo.Children.Add(pilha);
            Loaded += delegate { sim.Focus(); };
        }

        /// <summary>Pergunta sim/não. Tipo "perigo" pinta o botão de vermelho.</summary>
        public static bool Perguntar(string sobrelinha, string titulo, string texto, string botaoSim, string botaoNao, string tipo)
        {
            var m = new Mensagem(sobrelinha, titulo, texto, tipo, botaoSim, botaoNao);
            m.ShowDialog();
            return m._sim;
        }

        /// <summary>Aviso com um botão só. Tipo: "info", "aviso", "erro" ou "ok".</summary>
        public static void Avisar(string sobrelinha, string titulo, string texto, string tipo)
        {
            new Mensagem(sobrelinha, titulo, texto, tipo, "Entendi", null).ShowDialog();
        }
    }
}
