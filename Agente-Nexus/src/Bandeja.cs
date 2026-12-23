using System;
using System.Security.Principal;
using System.ServiceProcess;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Input;
using System.Windows.Threading;
using Nexus.Vidro;
using WinForms = System.Windows.Forms;

namespace AgenteNexus
{
    /// <summary>
    /// A janela do agente: situação, coleta, conexão e diagnóstico numa tela só,
    /// no visual de vidro do Nexus (Ui\Vidro.cs, Ui\Tema.xaml).
    ///
    /// ## Por que uma janela só
    ///
    /// Antes, "Configurar conexão" abria um segundo processo elevado (UAC),
    /// pedia a senha numa janela e só então mostrava o formulário em outra.
    /// Agora a conexão é uma seção desta janela: o usuário preenche, e o
    /// serviço (SYSTEM) recebe o pedido pelo `CanalLocal`, confere a senha
    /// no Nexus quando a máquina já está vinculada, e grava.
    /// </summary>
    public class JanelaAgente : JanelaVidro
    {
        private readonly TextBlock _servico;
        private readonly Border _ponto;
        private readonly Border _seloSituacao;
        private readonly TextBlock _situacao;
        private readonly TextBlock _explicacao;
        private readonly TextBlock _servidor;
        private readonly TextBlock _ativo;
        private readonly TextBlock _ultima;
        private readonly TextBlock _proxima;
        private readonly TextBlock _diagnostico;
        private readonly Button _sincronizar;
        private readonly Button _alternar;

        // Cartão "aguardando aprovação" (agente 1.2).
        private readonly Border _cartaoFila;
        private readonly TextBlock _conferencia;
        private readonly TextBlock _filaTexto;
        private readonly TextBlock _filaDominio;
        private readonly TextBlock _filaProtecao;
        private readonly StackPanel _etapas;
        private string _rotuloSincronizar = "Sincronizar agora";

        private readonly Border _conexao;
        private readonly TextBox _campoServidor;
        private readonly TextBox _campoCodigo;
        private readonly FrameworkElement _blocoSenha;
        private readonly PasswordBox _campoSenha;
        private readonly ContentControl _avisoConexao;
        private readonly Button _conectar;

        private bool _conexaoAberta;
        private bool _abriuSozinha;
        private bool _semConfiguracao;
        private bool _vinculado;
        private bool _conectando;
        private bool _sincronizando;
        private string _falhaManual;
        private string _tentativaAoSolicitar;
        private DateTime _solicitadoEm;
        private string _tipoSituacao;

        public JanelaAgente() : base("Agente Nexus", "AGENTE NEXUS", 820, double.NaN, true)
        {
            // ------------------------------------------------------ serviço (barra de cima)
            var linhaServico = new StackPanel { Orientation = Orientation.Horizontal };
            _ponto = new Border { Width = 8, Height = 8, CornerRadius = new CornerRadius(4), Margin = new Thickness(0, 0, 8, 0), VerticalAlignment = VerticalAlignment.Center };
            _servico = new TextBlock { FontSize = 12, FontWeight = FontWeights.SemiBold, Foreground = V.Res("TextDim"), VerticalAlignment = VerticalAlignment.Center };
            linhaServico.Children.Add(_ponto);
            linhaServico.Children.Add(_servico);
            var pilulaServico = Cartao(linhaServico, 0);
            pilulaServico.CornerRadius = new CornerRadius(22);
            pilulaServico.Padding = new Thickness(14, 0, 16, 0);
            pilulaServico.Height = 44;
            Barra.Children.Add(pilulaServico);

            var pilha = new StackPanel();

            // ------------------------------------------------------ situação
            var heroi = new Grid();
            heroi.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
            heroi.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            heroi.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
            _seloSituacao = V.Selo("\uE73E", "Good", 58, false);
            _seloSituacao.Margin = new Thickness(0, 2, 18, 0);
            heroi.Children.Add(_seloSituacao);
            var textos = new StackPanel { VerticalAlignment = VerticalAlignment.Center };
            textos.Children.Add(V.Sobrelinha("SITUAÇÃO  ·  " + Environment.MachineName.ToUpperInvariant()));
            _situacao = V.Manchete("", 26);
            _situacao.Margin = new Thickness(0, 2, 0, 2);
            textos.Children.Add(_situacao);
            _explicacao = V.Corpo("");
            textos.Children.Add(_explicacao);
            Grid.SetColumn(textos, 1);
            heroi.Children.Add(textos);
            _sincronizar = V.Primario("Sincronizar agora", "\uE895");
            _sincronizar.VerticalAlignment = VerticalAlignment.Center;
            _sincronizar.Margin = new Thickness(18, 0, 0, 0);
            _sincronizar.Click += delegate { Sincronizar(); };
            Grid.SetColumn(_sincronizar, 2);
            heroi.Children.Add(_sincronizar);
            pilha.Children.Add(Cartao(heroi, 22));

            // ------------------------------------------------------ fila de aprovação
            //
            // Aparece enquanto a TI não aprovou a máquina no Nexus. O código de
            // conferência é o mesmo que a TI vê ao lado da máquina na fila:
            // quem está na estação pode ditar por telefone, e a TI aprova
            // sabendo que é esta máquina, e não outra com o mesmo nome.
            var fila = new Grid();
            fila.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            fila.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(22) });
            fila.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(250) });
            var esquerda = new StackPanel();
            esquerda.Children.Add(V.Sobrelinha("CÓDIGO DE CONFERÊNCIA"));
            _conferencia = new TextBlock
            {
                FontSize = 38, FontWeight = FontWeights.Bold, Foreground = V.Res("Text"), Margin = new Thickness(0, 4, 0, 6),
                FontFamily = new System.Windows.Media.FontFamily("Cascadia Mono, Consolas"),
            };
            System.Windows.Automation.AutomationProperties.SetName(_conferencia, "Código de conferência");
            esquerda.Children.Add(_conferencia);
            _filaTexto = V.Corpo("");
            esquerda.Children.Add(_filaTexto);
            _etapas = new StackPanel { Orientation = Orientation.Horizontal, Margin = new Thickness(0, 14, 0, 0) };
            esquerda.Children.Add(_etapas);
            fila.Children.Add(esquerda);
            var direita = new StackPanel { VerticalAlignment = VerticalAlignment.Center };
            direita.Children.Add(LinhaFila("\uE968", "Domínio", out _filaDominio));
            direita.Children.Add(LinhaFila("\uE72E", "Proteção da chave", out _filaProtecao));
            Grid.SetColumn(direita, 2);
            fila.Children.Add(direita);
            _cartaoFila = Cartao(fila, 22);
            _cartaoFila.Margin = new Thickness(0, 8, 0, 0);
            _cartaoFila.Visibility = Visibility.Collapsed;
            pilha.Children.Add(_cartaoFila);

            // ------------------------------------------------------ dados
            var dados = new UniformGrid { Columns = 2, Margin = new Thickness(-6, 8, -6, 0) };
            dados.Children.Add(Dado("\uE774", "Servidor", out _servidor));
            dados.Children.Add(Dado("\uE7F8", "Ativo vinculado", out _ativo));
            dados.Children.Add(Dado("\uE930", "Último envio bem-sucedido", out _ultima));
            dados.Children.Add(Dado("\uE916", "Coleta automática (definida no Nexus)", out _proxima));
            pilha.Children.Add(dados);

            // ------------------------------------------------------ conexão
            var conexao = new StackPanel();
            conexao.Children.Add(V.Sobrelinha("CONEXÃO COM O NEXUS"));
            var ajuda = new TextBlock
            {
                Text = "Endereço do Nexus. O código de instalação é opcional: sem ele, a máquina entra na fila de aprovação da TI "
                    + "(ou é aprovada sozinha, se estiver no domínio e a TI permitir).",
                FontSize = 12.5, Foreground = V.Res("TextDim"), TextWrapping = TextWrapping.Wrap, Margin = new Thickness(0, 4, 0, 12),
            };
            conexao.Children.Add(ajuda);
            var campos = new Grid();
            campos.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            campos.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(14) });
            campos.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(220) });
            campos.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
            campos.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
            _campoServidor = new TextBox();
            campos.Children.Add(V.Campo("Endereço do servidor", _campoServidor));
            _campoCodigo = new TextBox { CharacterCasing = CharacterCasing.Upper };
            var blocoCodigo = V.Campo("Código de instalação (opcional)", _campoCodigo);
            Grid.SetColumn(blocoCodigo, 2);
            campos.Children.Add(blocoCodigo);
            _campoSenha = new PasswordBox();
            _blocoSenha = V.Campo("Senha do agente (exigida para trocar um vínculo ativo)", _campoSenha);
            _blocoSenha.Margin = new Thickness(0, 12, 0, 0);
            Grid.SetRow(_blocoSenha, 1);
            campos.Children.Add(_blocoSenha);
            _conectar = V.Primario("Conectar", "\uE71B");
            _conectar.VerticalAlignment = VerticalAlignment.Bottom;
            _conectar.Margin = new Thickness(0, 12, 0, 0);
            _conectar.Click += delegate { Conectar(); };
            Grid.SetRow(_conectar, 1);
            Grid.SetColumn(_conectar, 2);
            campos.Children.Add(_conectar);
            conexao.Children.Add(campos);
            _avisoConexao = new ContentControl();
            conexao.Children.Add(_avisoConexao);
            _conexao = Cartao(conexao, 20);
            _conexao.Margin = new Thickness(0, 8, 0, 0);
            _conexao.Visibility = Visibility.Collapsed;
            pilha.Children.Add(_conexao);

            // ------------------------------------------------------ diagnóstico
            var diag = new StackPanel();
            diag.Children.Add(V.Sobrelinha("DIAGNÓSTICO"));
            _diagnostico = new TextBlock { FontSize = 12.5, Foreground = V.Res("TextDim"), TextWrapping = TextWrapping.Wrap, Margin = new Thickness(0, 6, 0, 0) };
            var rolagem = new ScrollViewer { Content = _diagnostico, MaxHeight = 96, VerticalScrollBarVisibility = ScrollBarVisibility.Auto };
            System.Windows.Automation.AutomationProperties.SetName(_diagnostico, "Diagnóstico");
            diag.Children.Add(rolagem);
            var cartaoDiag = Cartao(diag, 18);
            cartaoDiag.Margin = new Thickness(0, 8, 0, 0);
            pilha.Children.Add(cartaoDiag);

            // ------------------------------------------------------ ações
            var acoes = new DockPanel { Margin = new Thickness(0, 16, 0, 0), LastChildFill = false };
            _alternar = V.Secundario("Configurar conexão", "\uE713");
            _alternar.Click += delegate { MostrarConexao(!_conexaoAberta); };
            acoes.Children.Add(_alternar);
            var versao = new TextBlock
            {
                Text = "Versão " + VersaoDoArquivo() + "  ·  " + Environment.MachineName,
                FontSize = 11.5, VerticalAlignment = VerticalAlignment.Center,
                // Fica sobre o canto escuro do fundo líquido.
                Foreground = new System.Windows.Media.SolidColorBrush(System.Windows.Media.Color.FromArgb(225, 255, 255, 255)),
            };
            DockPanel.SetDock(versao, Dock.Right);
            acoes.Children.Add(versao);
            pilha.Children.Add(acoes);

            Corpo.Children.Add(pilha);
            Loaded += delegate
            {
                if (_semConfiguracao && !_abriuSozinha)
                {
                    _abriuSozinha = true;
                    MostrarConexao(true);
                }
                else _sincronizar.Focus();
            };
            Recarregar();
        }

        /// <summary>Versão do .exe (a do produto, mantida por scripts\sync-version.py).</summary>
        private static string VersaoDoArquivo()
        {
            try
            {
                var v = new Version(System.Diagnostics.FileVersionInfo.GetVersionInfo(typeof(JanelaAgente).Assembly.Location).FileVersion);
                return v.ToString(3);
            }
            catch (Exception) { return "?"; }
        }

        private UIElement Dado(string glifo, string titulo, out TextBlock valor)
        {
            var linha = new DockPanel();
            var bola = new Border { Width = 38, Height = 38, CornerRadius = new CornerRadius(19), Margin = new Thickness(0, 0, 12, 0), Background = V.Res("Surface4") };
            var g = V.Glifo(glifo, 16, "AccentText");
            g.SetResourceReference(TextBlock.ForegroundProperty, "AccentText");
            g.HorizontalAlignment = HorizontalAlignment.Center;
            bola.Child = g;
            DockPanel.SetDock(bola, Dock.Left);
            linha.Children.Add(bola);
            var textos = new StackPanel { VerticalAlignment = VerticalAlignment.Center };
            textos.Children.Add(new TextBlock { Text = titulo, FontSize = 11.5, Foreground = V.Res("TextMute"), TextTrimming = TextTrimming.CharacterEllipsis });
            valor = new TextBlock { FontSize = 14, FontWeight = FontWeights.SemiBold, Foreground = V.Res("Text"), TextTrimming = TextTrimming.CharacterEllipsis, Margin = new Thickness(0, 2, 0, 0) };
            System.Windows.Automation.AutomationProperties.SetName(valor, titulo);
            textos.Children.Add(valor);
            linha.Children.Add(textos);
            var cartao = Cartao(linha, 14);
            cartao.Margin = new Thickness(6, 6, 6, 6);
            return cartao;
        }

        private UIElement LinhaFila(string glifo, string titulo, out TextBlock valor)
        {
            var linha = new DockPanel { Margin = new Thickness(0, 4, 0, 4) };
            var bola = new Border { Width = 34, Height = 34, CornerRadius = new CornerRadius(17), Margin = new Thickness(0, 0, 10, 0), Background = V.Res("Surface4") };
            var g = V.Glifo(glifo, 14, "AccentText");
            g.HorizontalAlignment = HorizontalAlignment.Center;
            bola.Child = g;
            DockPanel.SetDock(bola, Dock.Left);
            linha.Children.Add(bola);
            var textos = new StackPanel { VerticalAlignment = VerticalAlignment.Center };
            textos.Children.Add(new TextBlock { Text = titulo, FontSize = 11, Foreground = V.Res("TextMute") });
            valor = new TextBlock { FontSize = 13, FontWeight = FontWeights.SemiBold, Foreground = V.Res("Text"), TextTrimming = TextTrimming.CharacterEllipsis };
            System.Windows.Automation.AutomationProperties.SetName(valor, titulo);
            textos.Children.Add(valor);
            linha.Children.Add(textos);
            return linha;
        }

        /// <summary>Etapas: inscrita → aprovação da TI → coleta. `atual` 0..2; `erro` pinta a etapa atual de vermelho.</summary>
        private void PintarEtapas(int atual, bool erro)
        {
            _etapas.Children.Clear();
            string[] nomes = { "Inscrita", "Aprovação da TI", "Coleta" };
            for (int i = 0; i < nomes.Length; i++)
            {
                bool feita = i < atual, agora = i == atual;
                var pilula = new Border { CornerRadius = new CornerRadius(14), Padding = new Thickness(10, 5, 12, 5), Margin = new Thickness(0, 0, 8, 0) };
                pilula.SetResourceReference(Border.BackgroundProperty, feita ? "Good" : agora ? (erro ? "Danger" : "Warn") : "Surface4");
                var conteudo = new StackPanel { Orientation = Orientation.Horizontal };
                var g = V.Glifo(feita ? "\uE73E" : agora ? (erro ? "\uE711" : "\uE823") : "\uE91F", 11, "Text");
                g.Margin = new Thickness(0, 0, 6, 0);
                if (feita || agora) g.Foreground = System.Windows.Media.Brushes.White;
                conteudo.Children.Add(g);
                var t = new TextBlock { Text = nomes[i], FontSize = 12, FontWeight = FontWeights.SemiBold };
                if (feita || agora) t.Foreground = System.Windows.Media.Brushes.White; else t.Foreground = V.Res("TextDim");
                conteudo.Children.Add(t);
                pilula.Child = conteudo;
                _etapas.Children.Add(pilula);
            }
        }

        /// <summary>Mostra (ou esconde) o cartão da fila conforme a situação no Nexus.</summary>
        private void PintarFila(StatusVinculo cfg)
        {
            string estado = cfg == null ? null : cfg.Estado;
            bool mostrar = estado == "pendente" || estado == "recusado" || estado == "suspenso" || estado == "revogado";
            _cartaoFila.Visibility = mostrar ? Visibility.Visible : Visibility.Collapsed;
            if (!mostrar) return;
            _conferencia.Text = string.IsNullOrEmpty(cfg.Conferencia) ? "— — —" : cfg.Conferencia;
            _filaDominio.Text = string.IsNullOrEmpty(cfg.Dominio) ? "Fora do domínio" : cfg.Dominio;
            _filaProtecao.Text = cfg.Protecao == "tpm" ? "TPM do computador" : cfg.Protecao == "windows" ? "Windows (sem TPM)" : "—";
            if (estado == "pendente")
            {
                _filaTexto.Text = "Se a TI pedir, informe este código: ele aparece ao lado desta máquina na fila de aprovação "
                    + "do Nexus e confirma que é esta máquina.";
                PintarEtapas(1, false);
            }
            else if (estado == "suspenso")
            {
                _filaTexto.Text = "O vínculo está suspenso no Nexus. A coleta volta sozinha quando a TI reativar a máquina.";
                PintarEtapas(2, true);
            }
            else
            {
                _filaTexto.Text = estado == "recusado"
                    ? "A TI recusou esta máquina. Depois de corrigir o que foi pedido, use \"Conectar\" de novo para voltar à fila."
                    : "Esta máquina não pode mais enviar dados ao Nexus. Fale com a TI.";
                PintarEtapas(1, true);
            }
        }

        /// <summary>Abre ou fecha a seção de conexão; a janela cresce em vez de espremer o resto.</summary>
        public void MostrarConexao(bool abrir)
        {
            if (_conectando && !abrir) return;
            _conexaoAberta = abrir;
            _conexao.Visibility = abrir ? Visibility.Visible : Visibility.Collapsed;
            if (abrir) V.Entrar(_conexao);
            AtualizarRotulos();
            _conectar.IsDefault = abrir;
            if (abrir)
            {
                Dispatcher.BeginInvoke(new Action(() =>
                {
                    if (string.IsNullOrWhiteSpace(_campoServidor.Text)) _campoServidor.Focus();
                    else _campoCodigo.Focus();
                }), DispatcherPriority.Input);
            }
            else _avisoConexao.Content = null;
        }

        private void AtualizarRotulos()
        {
            V.TextoDoBotao(_alternar, _conexaoAberta ? "Ocultar conexão" : _vinculado ? "Alterar conexão" : "Configurar conexão");
            V.TextoDoBotao(_conectar, _conectando ? "Conectando…" : _vinculado ? "Trocar vínculo" : "Conectar");
            _blocoSenha.Visibility = _vinculado ? Visibility.Visible : Visibility.Collapsed;
        }

        private async void Conectar()
        {
            if (_conectando) return;
            string servidor = _campoServidor.Text.Trim().TrimEnd('/');
            string codigo = _campoCodigo.Text.Trim();
            Uri endereco;
            if (!Uri.TryCreate(servidor, UriKind.Absolute, out endereco)
                || (endereco.Scheme != Uri.UriSchemeHttp && endereco.Scheme != Uri.UriSchemeHttps)
                || !string.IsNullOrEmpty(endereco.UserInfo))
            {
                Avisar("Informe o endereço completo do Nexus, começando com https:// ou http://.", false);
                return;
            }
            if (codigo.Length > 0 && codigo.Length < 4)
            {
                Avisar("Código de instalação inválido. Deixe em branco para enviar a máquina à fila de aprovação.", false);
                return;
            }
            if (_vinculado && _campoSenha.Password.Length == 0)
            {
                Avisar("Esta máquina já está vinculada. Informe a senha do agente para trocar o vínculo.", false);
                _campoSenha.Focus();
                return;
            }

            _conectando = true;
            Ocupada = true;
            _campoServidor.IsEnabled = _campoCodigo.IsEnabled = _campoSenha.IsEnabled = _conectar.IsEnabled = _alternar.IsEnabled = false;
            AtualizarRotulos();
            Avisar("Coletando o inventário e falando com o Nexus. Pode levar até um minuto…", null);
            string senha = _campoSenha.Password;
            CanalLocal.Resposta r;
            try
            {
                r = await Task.Run(() => CanalLocal.Vincular(servidor, codigo, senha));
            }
            finally
            {
                _conectando = false;
                Ocupada = false;
            }
            _campoServidor.IsEnabled = _campoCodigo.IsEnabled = _campoSenha.IsEnabled = _conectar.IsEnabled = _alternar.IsEnabled = true;
            _campoSenha.Clear();
            if (r.Ok) _campoCodigo.Clear();
            Recarregar();
            Avisar(r.Mensagem, r.Ok);
        }

        /// <summary>Mensagem da seção de conexão. `ok` nulo = andamento.</summary>
        private void Avisar(string texto, bool? ok)
        {
            _avisoConexao.Content = string.IsNullOrEmpty(texto) ? null : V.Nota(texto, ok == null ? "info" : ok.Value ? "ok" : "erro");
        }

        private async void Sincronizar()
        {
            if (_sincronizando) return;
            _sincronizando = true;
            _falhaManual = null;
            _sincronizar.IsEnabled = false;
            V.TextoDoBotao(_sincronizar, "Sincronizando…");
            _diagnostico.Text = "Solicitando a coleta ao serviço…";
            try
            {
                var anterior = EstadoLocal.Ler().UltimoEnvio;
                await Task.Run(() =>
                {
                    if (Modo.Autonomo)
                    {
                        if (ServicoAgente.Local == null) throw new InvalidOperationException();
                        ServicoAgente.Local.SolicitarColeta();
                        return;
                    }
                    using (var servico = new ServiceController("NexusAgente"))
                        servico.ExecuteCommand(ServicoAgente.SincronizarAgora);
                });
                _tentativaAoSolicitar = anterior;
                _solicitadoEm = DateTime.UtcNow;
            }
            catch (Exception)
            {
                _falhaManual = "Não foi possível solicitar a coleta ao serviço do Windows.";
            }
            finally
            {
                V.TextoDoBotao(_sincronizar, _rotuloSincronizar);
                _sincronizando = false;
                Recarregar();
            }
        }

        public void Recarregar()
        {
            Recarregar(EstadoServico.Consultar(), CanalLocal.Status(), EstadoLocal.Ler());
        }

        internal void Recarregar(ServiceControllerStatus? servico, StatusVinculo estadoVinculo, EstadoLocal est)
        {
            _servico.Text = (Modo.Autonomo ? "Modo de teste, sem serviço · " : "Serviço do Windows · ") + EstadoServico.Rotulo(servico);
            _ponto.SetResourceReference(Border.BackgroundProperty,
                servico == ServiceControllerStatus.Running ? "Good" : servico == null ? "Danger" : "Warn");
            var cfg = string.IsNullOrEmpty(estadoVinculo.Servidor) ? null : estadoVinculo;
            _vinculado = estadoVinculo.Erro == null && cfg != null && cfg.AtivoId > 0 && !cfg.RegistroPendente;
            _servidor.Text = estadoVinculo.Erro != null ? "Indisponível" : cfg == null ? "Não configurado" : cfg.Servidor;
            _servidor.ToolTip = _servidor.Text;
            string estado = cfg == null ? null : cfg.Estado;
            bool naFila = estado == "pendente" || estado == "recusado" || estado == "suspenso" || estado == "revogado";
            _ativo.Text = estadoVinculo.Erro != null ? "Indisponível" : cfg == null ? "Não vinculado"
                : estado == "pendente" ? "Aguardando aprovação"
                : cfg.AtivoId <= 0 || cfg.RegistroPendente ? "Aguardando vínculo" : "#" + cfg.AtivoId;
            PintarFila(estadoVinculo.Erro == null ? cfg : null);
            _rotuloSincronizar = naFila ? "Verificar agora" : "Sincronizar agora";
            if (!_sincronizando) V.TextoDoBotao(_sincronizar, _rotuloSincronizar);
            _ultima.Text = Quando(est.UltimoSucesso);
            _proxima.Text = Proxima(cfg == null ? 0 : cfg.IntervaloInventarioMinutos, est.UltimoEnvio);
            _proxima.ToolTip = _proxima.Text;
            if (cfg != null && string.IsNullOrWhiteSpace(_campoServidor.Text) && !_conectando)
                _campoServidor.Text = cfg.Servidor;

            if (servico == ServiceControllerStatus.Stopped)
                MostrarSituacao("Coleta parada", "O serviço do agente está parado. Um administrador pode iniciá-lo pelo menu do ícone.", "aviso");
            else if (servico == null)
                MostrarSituacao("Serviço não encontrado", "O serviço do agente não está instalado. Reinstale o Agente Nexus.", "erro");
            else if (estadoVinculo.Erro != null)
                MostrarSituacao("Configuração indisponível", estadoVinculo.Erro, "erro");
            else if (cfg == null)
                MostrarSituacao("Não configurado", "Informe o endereço do Nexus e o código de instalação abaixo.", "aviso");
            else if (estado == "pendente")
                MostrarSituacao("Aguardando aprovação", string.IsNullOrEmpty(cfg.Mensagem)
                    ? "A TI precisa aprovar esta máquina no Nexus." : cfg.Mensagem, "espera");
            else if (estado == "recusado")
                MostrarSituacao("Recusada pela TI", cfg.Mensagem ?? "A TI recusou esta máquina no Nexus.", "erro");
            else if (estado == "suspenso")
                MostrarSituacao("Vínculo suspenso", cfg.Mensagem ?? "O vínculo desta máquina está suspenso no Nexus.", "aviso");
            else if (estado == "revogado")
                MostrarSituacao("Vínculo revogado", cfg.Mensagem ?? "O vínculo desta máquina foi revogado no Nexus.", "erro");
            else if (cfg.RegistroPendente)
                MostrarSituacao("Aguardando vínculo", "O agente tenta vincular esta máquina automaticamente.", "aviso");
            else if (string.IsNullOrEmpty(est.UltimoEnvio))
                MostrarSituacao("Aguardando primeiro envio", "O inventário será enviado automaticamente em instantes.", "aviso");
            else if (est.Ok)
                MostrarSituacao("Inventário em dia", "O agente se comunicou com o Nexus no último envio.", "ok");
            else
                MostrarSituacao("Último envio falhou", "O agente tentará novamente no próximo ciclo. Veja o diagnóstico abaixo.", "erro");

            _semConfiguracao = cfg == null && estadoVinculo.Erro == null;
            if (IsLoaded && _semConfiguracao && !_conexaoAberta && !_abriuSozinha)
            {
                _abriuSozinha = true;
                MostrarConexao(true);
            }
            else AtualizarRotulos();

            if (_sincronizando) return;
            bool aguardando = _solicitadoEm != default(DateTime) && est.UltimoEnvio == _tentativaAoSolicitar
                && DateTime.UtcNow - _solicitadoEm < TimeSpan.FromSeconds(30);
            if (!aguardando) _solicitadoEm = default(DateTime);
            if (_falhaManual != null)
                _diagnostico.Text = _falhaManual;
            else if (aguardando)
                _diagnostico.Text = "Coleta solicitada. Aguardando a atualização do último envio…";
            else if (estadoVinculo.Erro != null)
                _diagnostico.Text = estadoVinculo.Erro;
            else if (!est.Ok && !string.IsNullOrWhiteSpace(est.Mensagem))
                _diagnostico.Text = "Última tentativa em " + Quando(est.UltimoEnvio) + ":" + Environment.NewLine + est.Mensagem;
            else
                _diagnostico.Text = "Nenhuma falha registrada no último envio.";
            _sincronizar.IsEnabled = !aguardando && cfg != null && estadoVinculo.Erro == null && servico == ServiceControllerStatus.Running;
        }

        private void MostrarSituacao(string titulo, string descricao, string tipo)
        {
            _situacao.Text = titulo;
            _explicacao.Text = descricao;
            if (tipo == _tipoSituacao) return;
            _tipoSituacao = tipo;
            _seloSituacao.SetResourceReference(Border.BackgroundProperty, tipo == "ok" ? "Good" : tipo == "erro" ? "Danger" : "Warn");
            ((TextBlock)_seloSituacao.Child).Text = tipo == "ok" ? "\uE73E" : tipo == "erro" ? "\uE711" : tipo == "espera" ? "\uE823" : "\uE7BA";
        }

        internal static string RotuloIntervalo(int minutos)
        {
            if (minutos % 60 != 0) return minutos + " minutos";
            int horas = minutos / 60;
            return horas == 1 ? "1 hora" : horas + " horas";
        }

        private static string Proxima(int minutos, string ultimoEnvio)
        {
            if (minutos <= 0) return "Aguardando o Nexus";
            string texto = "A cada " + RotuloIntervalo(minutos);
            DateTime quando;
            if (!string.IsNullOrEmpty(ultimoEnvio) && DateTime.TryParse(ultimoEnvio, out quando))
            {
                var proxima = quando.ToLocalTime().AddMinutes(minutos);
                if (proxima > DateTime.Now) texto += " · próxima ≈ " + proxima.ToString("HH:mm");
            }
            return texto;
        }

        private static string Quando(string iso)
        {
            DateTime quando;
            if (string.IsNullOrEmpty(iso)) return "Sem registro";
            return DateTime.TryParse(iso, out quando) ? quando.ToLocalTime().ToString("dd/MM/yyyy HH:mm:ss") : iso;
        }
    }

    /// <summary>Confirmação do termo de entrega, no mesmo visual.</summary>
    public class JanelaTermo : JanelaVidro
    {
        private readonly string _identidade;
        private readonly StackPanel _pilha = new StackPanel { Margin = new Thickness(6, 4, 6, 0) };

        public JanelaTermo(string identidade) : base("Confirmar termo de entrega", "AGENTE NEXUS", 520, double.NaN, false)
        {
            _identidade = identidade;
            Corpo.Children.Add(_pilha);
            MostrarFormulario();
        }

        private void MostrarFormulario()
        {
            _pilha.Children.Clear();
            _pilha.Children.Add(V.Sobrelinha("TERMO DE ENTREGA"));
            _pilha.Children.Add(V.Manchete("Confirmar o\nrecebimento", 28));
            var corpo = V.Corpo("Digite o código de 10 caracteres que aparece no Nexus. A confirmação fica registrada com a sua sessão do Windows.");
            corpo.Margin = new Thickness(0, 0, 0, 16);
            _pilha.Children.Add(corpo);

            var caixa = new StackPanel();
            caixa.Children.Add(new TextBlock { Text = "Sessão do Windows", FontSize = 11.5, Foreground = V.Res("TextMute") });
            caixa.Children.Add(V.Texto(_identidade, 14, "Text", FontWeights.SemiBold));
            caixa.Children.Add(V.Separador());
            var codigo = new TextBox
            {
                MaxLength = 10, CharacterCasing = CharacterCasing.Upper, FontSize = 18, Height = 46,
                FontFamily = new System.Windows.Media.FontFamily("Cascadia Mono, Consolas"), HorizontalContentAlignment = HorizontalAlignment.Center,
            };
            caixa.Children.Add(V.Campo("Código exibido no Nexus", codigo));
            _pilha.Children.Add(Cartao(caixa, 18));
            var aviso = new ContentControl();
            _pilha.Children.Add(aviso);

            var botoes = new StackPanel { Orientation = Orientation.Horizontal, HorizontalAlignment = HorizontalAlignment.Right, Margin = new Thickness(0, 20, 0, 0) };
            var cancelar = V.Fantasma("Cancelar");
            cancelar.IsCancel = true;
            cancelar.Click += delegate { Close(); };
            var confirmar = V.Primario("Confirmar neste PC", "\uE73E");
            confirmar.IsDefault = true;
            confirmar.Click += async delegate
            {
                string valor = codigo.Text.Trim().ToUpperInvariant();
                if (!Regex.IsMatch(valor, @"^[A-Z2-9]{10}$"))
                {
                    aviso.Content = V.Nota("Confira o código exibido no Nexus: são 10 letras e números.", "erro");
                    return;
                }
                Ocupada = true;
                codigo.IsEnabled = confirmar.IsEnabled = cancelar.IsEnabled = false;
                aviso.Content = V.Nota("Confirmando no Nexus…", "info");
                bool ok;
                try { ok = await Task.Run(() => CanalLocal.EnviarTermo(valor)); }
                catch (Exception) { ok = false; }
                Ocupada = false;
                if (ok) { MostrarConfirmado(); return; }
                aviso.Content = V.Nota("O Nexus não aceitou a confirmação. Confira o código, a sessão do Windows e a conexão.", "erro");
                codigo.IsEnabled = confirmar.IsEnabled = cancelar.IsEnabled = true;
                codigo.Focus();
            };
            botoes.Children.Add(cancelar);
            botoes.Children.Add(confirmar);
            _pilha.Children.Add(botoes);
            Loaded += delegate { codigo.Focus(); };
        }

        private void MostrarConfirmado()
        {
            _pilha.Children.Clear();
            var selo = V.Selo("\uE73E", "Good", 60, true);
            selo.Margin = new Thickness(0, 4, 0, 16);
            _pilha.Children.Add(selo);
            _pilha.Children.Add(V.Sobrelinha("TERMO DE ENTREGA"));
            _pilha.Children.Add(V.Manchete("Confirmação\nrecebida.", 28));
            _pilha.Children.Add(V.Corpo("O termo foi enviado ao Nexus com a sua sessão do Windows."));
            var fechar = V.Primario("Fechar", null);
            fechar.IsDefault = fechar.IsCancel = true;
            fechar.HorizontalAlignment = HorizontalAlignment.Right;
            fechar.Margin = new Thickness(0, 20, 0, 0);
            fechar.Click += delegate { Close(); };
            _pilha.Children.Add(fechar);
            V.Entrar(_pilha);
        }
    }

    internal static class EstadoServico
    {
        internal static ServiceControllerStatus? Consultar()
        {
            // Modo de teste: quem coleta é a própria bandeja, que está aberta.
            if (Modo.Autonomo) return ServiceControllerStatus.Running;
            try
            {
                using (var servico = new ServiceController("NexusAgente"))
                    return servico.Status;
            }
            catch (InvalidOperationException) { return null; }
            catch (System.ComponentModel.Win32Exception) { return null; }
        }

        internal static string Rotulo(ServiceControllerStatus? estado)
        {
            switch (estado)
            {
                case ServiceControllerStatus.Running: return "Em execução";
                case ServiceControllerStatus.Stopped: return "Parado";
                case ServiceControllerStatus.StartPending: return "Iniciando";
                case ServiceControllerStatus.StopPending: return "Parando";
                case ServiceControllerStatus.Paused: return "Pausado";
                default: return "Status indisponível";
            }
        }
    }

    /// <summary>Cores do menu do ícone, no tom do Nexus (o padrão do Windows Forms é cinza).</summary>
    internal sealed class CoresDoMenu : WinForms.ProfessionalColorTable
    {
        private static readonly System.Drawing.Color Branco = System.Drawing.Color.White;
        private static readonly System.Drawing.Color Menta = System.Drawing.Color.FromArgb(226, 246, 235);
        private static readonly System.Drawing.Color Borda = System.Drawing.Color.FromArgb(196, 222, 207);
        public override System.Drawing.Color ToolStripDropDownBackground { get { return Branco; } }
        public override System.Drawing.Color ImageMarginGradientBegin { get { return Branco; } }
        public override System.Drawing.Color ImageMarginGradientMiddle { get { return Branco; } }
        public override System.Drawing.Color ImageMarginGradientEnd { get { return Branco; } }
        public override System.Drawing.Color MenuBorder { get { return Borda; } }
        public override System.Drawing.Color MenuItemBorder { get { return Menta; } }
        public override System.Drawing.Color MenuItemSelected { get { return Menta; } }
        public override System.Drawing.Color SeparatorDark { get { return Borda; } }
        public override System.Drawing.Color SeparatorLight { get { return Branco; } }
    }

    /// <summary>Ícone ao lado do relógio.</summary>
    public class Bandeja : IDisposable
    {
        private readonly WinForms.NotifyIcon _icone;
        private readonly DispatcherTimer _relogio = new DispatcherTimer { Interval = TimeSpan.FromSeconds(30) };
        private readonly DispatcherTimer _primeiroUso = new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(350) };
        private JanelaAgente _janela;

        public Bandeja(System.Threading.EventWaitHandle abrirPainel)
        {
            _icone = new WinForms.NotifyIcon
            {
                Icon = Icones.Criar(),
                Text = "Agente Nexus",
                Visible = true,
            };

            var menu = new WinForms.ContextMenuStrip
            {
                Renderer = new WinForms.ToolStripProfessionalRenderer(new CoresDoMenu()) { RoundedEdges = false },
                Font = new System.Drawing.Font("Segoe UI", 9.75f),
                ShowImageMargin = false,
                Padding = new WinForms.Padding(2, 6, 2, 6),
            };
            var abrir = Item(menu, "Abrir Agente Nexus", () => AbrirJanela(false));
            abrir.Font = new System.Drawing.Font(menu.Font, System.Drawing.FontStyle.Bold);
            Item(menu, "Configurar conexão", () => AbrirJanela(true));
            Item(menu, "Confirmar termo de entrega", ConfirmarTermoEntrega);
            var iniciar = Item(menu, "Iniciar serviço (administrador)", IniciarServico);
            menu.Opening += (s, e) => iniciar.Visible = EstadoServico.Consultar() == ServiceControllerStatus.Stopped;
            menu.Items.Add(new WinForms.ToolStripSeparator());
            // Fechar o ícone NÃO para a coleta: quem coleta é o serviço. Por
            // isso não pede senha nem elevação — e diz isso com todas as letras.
            Item(menu, "Fechar ícone", () =>
            {
                bool sim = Mensagem.Perguntar("ÍCONE DA BANDEJA", "Fechar o ícone?",
                    Modo.Autonomo
                        ? "Modo de teste: a coleta PARA até o próximo logon ou até você abrir o agente de novo."
                        : "A coleta de inventário continua em segundo plano pelo serviço do Windows. O ícone volta no próximo logon.",
                    "Fechar ícone", "Cancelar", Modo.Autonomo ? "aviso" : "info");
                if (sim) Encerrar();
            });
            _icone.ContextMenuStrip = menu;
            _icone.MouseClick += (s, e) => { if (e.Button == WinForms.MouseButtons.Left) AbrirJanela(false); };

            _relogio.Tick += delegate { AtualizarIcone(); };
            _relogio.Start();

            // O atalho do Menu Iniciar ativa o painel da bandeja da própria sessão.
            _primeiroUso.Tick += delegate { if (abrirPainel.WaitOne(0)) AbrirJanela(false); };
            _primeiroUso.Start();

            AtualizarIcone();
            AliviarMemoria();
        }

        private static WinForms.ToolStripItem Item(WinForms.ContextMenuStrip menu, string texto, Action acao)
        {
            var item = menu.Items.Add(texto, null, (s, e) => acao());
            item.Padding = new WinForms.Padding(6, 5, 18, 5);
            return item;
        }

        private async void IniciarServico()
        {
            try
            {
                int resultado = await Task.Run(() => Privilegio.ExecutarElevado("iniciar-servico"));
                if (resultado != 0 && resultado != 3)
                    Mensagem.Avisar("SERVIÇO DO WINDOWS", "Serviço não iniciado", "O Windows não concluiu a inicialização do serviço.", "aviso");
            }
            catch (Exception)
            {
                Mensagem.Avisar("SERVIÇO DO WINDOWS", "Serviço não iniciado", "Não foi possível iniciar o serviço do Agente Nexus.", "erro");
            }
            AtualizarIcone();
        }

        private void AtualizarIcone()
        {
            var servico = EstadoServico.Consultar();
            _icone.Text = Modo.Autonomo ? "Agente Nexus (teste) — coletando" : "Agente Nexus — serviço: " + EstadoServico.Rotulo(servico);
            if (_janela != null && _janela.IsVisible)
                _janela.Recarregar(servico, CanalLocal.Status(), EstadoLocal.Ler());
        }

        private void AbrirJanela(bool conexao)
        {
            if (_janela == null)
            {
                _janela = new JanelaAgente();
                _janela.Closed += delegate { _janela = null; AliviarMemoria(); };
                _janela.Show();
            }
            else
            {
                _janela.Recarregar();
                if (_janela.WindowState == WindowState.Minimized) _janela.WindowState = WindowState.Normal;
                _janela.Show();
            }
            if (conexao) _janela.MostrarConexao(true);
            _janela.Activate();
        }

        [System.Runtime.InteropServices.DllImport("psapi.dll")]
        private static extern bool EmptyWorkingSet(IntPtr processo);

        /// <summary>
        /// A janela usa WPF, que deixa dezenas de MB em uso depois de fechada.
        /// Na bandeja nada disso é necessário: devolve a memória ao Windows.
        /// </summary>
        private static void AliviarMemoria()
        {
            var espera = new DispatcherTimer { Interval = TimeSpan.FromSeconds(2) };
            espera.Tick += delegate
            {
                espera.Stop();
                GC.Collect();
                GC.WaitForPendingFinalizers();
                GC.Collect();
                try
                {
                    using (var eu = System.Diagnostics.Process.GetCurrentProcess())
                        EmptyWorkingSet(eu.Handle);
                }
                catch (Exception) { }
            };
            espera.Start();
        }

        private void ConfirmarTermoEntrega()
        {
            var status = CanalLocal.Status();
            Uri destino;
            if (status.Erro != null || status.AtivoId <= 0 || !Uri.TryCreate(status.Servidor, UriKind.Absolute, out destino)
                || destino.Scheme != Uri.UriSchemeHttps)
            {
                Mensagem.Avisar("TERMO DE ENTREGA", "Agente sem vínculo HTTPS",
                    "Vincule este agente ao endereço HTTPS do Nexus para confirmar a entrega.", "aviso");
                return;
            }
            string identidade;
            using (WindowsIdentity windows = WindowsIdentity.GetCurrent())
            {
                identidade = windows.Name;
                string[] partes = identidade.Split('\\');
                if (!windows.IsAuthenticated || windows.IsSystem || partes.Length != 2
                    || string.Equals(partes[0], Environment.MachineName, StringComparison.OrdinalIgnoreCase)
                    || string.Equals(partes[0], "NT AUTHORITY", StringComparison.OrdinalIgnoreCase))
                {
                    Mensagem.Avisar("TERMO DE ENTREGA", "Use a sua conta de rede",
                        "Abra o agente na sua sessão de rede do Windows (conta do domínio) para confirmar o termo.", "aviso");
                    return;
                }
            }
            new JanelaTermo(identidade).ShowDialog();
        }

        private void Encerrar()
        {
            if (ServicoAgente.Local != null) ServicoAgente.Local.PararLocal();
            _relogio.Stop();
            _icone.Visible = false;
            if (_janela != null) { _janela.Ocupada = false; _janela.Close(); }
            Application.Current.Shutdown();
        }

        public void Dispose()
        {
            _relogio.Stop();
            _primeiroUso.Stop();
            if (_icone != null) { _icone.Visible = false; _icone.Dispose(); }
        }
    }

    public static class EntradaBandeja
    {
        /// <summary>Abre a bandeja. Devolve o código de saída do processo.</summary>
        public static int Iniciar(bool logon)
        {
            if (System.Diagnostics.Process.GetCurrentProcess().SessionId == 0) return 0;
            try
            {
                bool primeira;
                using (var abrirPainel = new System.Threading.EventWaitHandle(!logon,
                    System.Threading.EventResetMode.AutoReset,
                    // Trava própria no modo de teste: convive com a bandeja do MSI.
                    Modo.Autonomo ? @"Local\NexusAgente.Teste.AbrirPainel" : @"Local\NexusAgente.AbrirPainel", out primeira))
                {
                    if (!primeira)
                    {
                        if (!logon) abrirPainel.Set();
                        return 0;
                    }

                    WinForms.Application.EnableVisualStyles();
                    var app = new Application { ShutdownMode = ShutdownMode.OnExplicitShutdown };
                    V.CarregarTema(app);
                    // Um erro numa tela não derruba o ícone (nem, no modo de teste, a coleta).
                    app.DispatcherUnhandledException += (s, e) => e.Handled = true;

                    if (Modo.Autonomo)
                    {
                        ServicoAgente.Local = new ServicoAgente();
                        ServicoAgente.Local.IniciarLocal();
                    }
                    try
                    {
                        using (new Bandeja(abrirPainel))
                            app.Run();
                    }
                    finally
                    {
                        if (ServicoAgente.Local != null) ServicoAgente.Local.PararLocal();
                    }
                }
                return 0;
            }
            catch (Exception) { return 1; }
        }
    }
}
