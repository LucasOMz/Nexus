// =====================================================================
// Janela comum aos instaladores do Agente Nexus (oficial e de teste):
// vitrine à esquerda, páginas à direita, progresso em etapas e erro.
// =====================================================================

using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Threading;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Effects;

namespace Nexus.Vidro
{
    public abstract class JanelaSetup : JanelaVidro
    {
        protected readonly ContentControl Pagina = new ContentControl { Margin = new Thickness(34, 6, 8, 0) };

        protected JanelaSetup(string titulo) : base(titulo, "AGENTE NEXUS", 940, 590, true)
        {
            Corpo.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(380) });
            Corpo.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            Corpo.Children.Add(Vitrine());
            Grid.SetColumn(Pagina, 1);
            Corpo.Children.Add(Pagina);
        }

        /// <summary>Para onde "Tentar de novo" volta depois de um erro.</summary>
        protected abstract UIElement PaginaDeVolta();

        protected void Mostrar(UIElement conteudo)
        {
            Pagina.Content = conteudo;
            V.Entrar(Pagina);
        }

        // ================================================================ moldura

        /// <summary>Vitrine: o que o agente coleta, e o que ele não toca.</summary>
        protected UIElement Vitrine()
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

        protected static UIElement Item(string glifo, string titulo, string legenda)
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

        protected static Grid GradePagina()
        {
            var g = new Grid();
            g.RowDefinitions.Add(new RowDefinition { Height = new GridLength(1, GridUnitType.Star) });
            g.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
            return g;
        }

        protected static UIElement Botoes(params Button[] botoes)
        {
            var linha = new StackPanel { Orientation = Orientation.Horizontal, HorizontalAlignment = HorizontalAlignment.Right, Margin = new Thickness(0, 14, 0, 0) };
            foreach (var b in botoes) linha.Children.Add(b);
            Grid.SetRow(linha, 1);
            return linha;
        }


        protected sealed class Etapa
        {
            public readonly string Rotulo;
            public readonly Action Trabalho;
            public TextBlock Icone, Texto;
            public Etapa(string rotulo, Action trabalho) { Rotulo = rotulo; Trabalho = trabalho; }
        }

        protected UIElement PaginaProgresso(string sobrelinha, string manchete, List<Etapa> etapas, out Border barra, out TextBlock status)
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

        protected static void Marcar(Etapa e, bool feita, TextBlock status)
        {
            e.Icone.Text = feita ? "\uE73E" : "\uE895";
            e.Icone.SetResourceReference(TextBlock.ForegroundProperty, feita ? "Good" : "AccentText");
            e.Texto.Foreground = V.Res(feita ? "TextDim" : "Text");
            e.Texto.FontWeight = feita ? FontWeights.Normal : FontWeights.SemiBold;
            if (!feita) status.Text = e.Rotulo + "…";
        }

        protected void Executar(List<Etapa> etapas, string sobrelinha, string manchete, Action concluido)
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

        protected UIElement PaginaErro(Exception erro)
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
            denovo.Click += delegate { Mostrar(PaginaDeVolta()); };
            g.Children.Add(Botoes(fechar, denovo));
            return g;
        }
    }
}
