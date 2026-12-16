using System;
using System.Drawing;
using System.Security.Principal;
using System.ServiceProcess;
using System.Text.RegularExpressions;
using System.Windows.Forms;

namespace AgenteNexus
{
    /// <summary>Tela de configuração — primeira execução.</summary>
    public class JanelaConfiguracao : Form
    {
        private readonly Campo _servidor;
        private readonly Campo _codigo;
        private readonly Label _erro;
        private readonly Botao _conectar;
        private bool _conectando;

        public JanelaConfiguracao()
        {
            Tema.PrepararJanela(this, "Configurar conexão — Agente Nexus", new Size(540, 374));
            FormBorderStyle = FormBorderStyle.FixedDialog;
            StartPosition = FormStartPosition.CenterParent;
            MaximizeBox = MinimizeBox = false;

            var cabecalho = Tema.CriarCabecalho("Configurar conexão", Environment.MachineName);
            cabecalho.Dock = DockStyle.Top;
            cabecalho.Height = 78;
            var atual = Configuracao.Carregar();
            var instrucoes = new Label
            {
                Text = "Informe o endereço do Nexus e um código de instalação de Administração → Sistema → Agente Nexus.",
                Font = Tema.Normal, ForeColor = Tema.TextoSuave, Bounds = new Rectangle(24, 96, 492, 43),
            };
            var rotuloServidor = new Label
            {
                Text = "Endereço do servidor", Font = Tema.Negrito, ForeColor = Tema.Texto,
                Bounds = new Rectangle(24, 145, 492, 20),
            };
            _servidor = new Campo(false) { Left = 24, Top = 168, Width = 492 };
            _servidor.Caixa.AccessibleName = rotuloServidor.Text;
            _servidor.Text = atual == null ? "" : atual.Servidor;

            var rotuloCodigo = new Label
            {
                Text = "Código de instalação", Font = Tema.Negrito, ForeColor = Tema.Texto,
                Bounds = new Rectangle(24, 223, 492, 20),
            };
            _codigo = new Campo(false) { Left = 24, Top = 246, Width = 492 };
            _codigo.Caixa.AccessibleName = rotuloCodigo.Text;
            _erro = new Label
            {
                Font = Tema.Pequena, ForeColor = Tema.Vermelho, Bounds = new Rectangle(24, 291, 492, 32),
            };

            var cancelar = new Botao
            {
                Text = "Cancelar", Preenchido = false, Left = 218, Top = 328, Width = 140,
                DialogResult = DialogResult.Cancel,
            };
            _conectar = new Botao
            {
                Text = atual == null ? "Conectar" : "Atualizar vínculo", Left = 368, Top = 328, Width = 148,
            };
            _conectar.Click += (s, e) => Conectar();
            Controls.AddRange(new Control[] { cabecalho, instrucoes, rotuloServidor, _servidor,
                rotuloCodigo, _codigo, _erro, cancelar, _conectar });
            AcceptButton = _conectar;
            CancelButton = cancelar;
            FormClosing += (s, e) => { if (_conectando && e.CloseReason == CloseReason.UserClosing) e.Cancel = true; };
            Shown += (s, e) => (atual == null ? _servidor.Caixa : _codigo.Caixa).Focus();
        }

        private async void Conectar()
        {
            string servidor = _servidor.Text.Trim().TrimEnd('/');
            string codigo = _codigo.Text.Trim();

            Uri endereco;
            if (!Uri.TryCreate(servidor, UriKind.Absolute, out endereco) ||
                (endereco.Scheme != Uri.UriSchemeHttp && endereco.Scheme != Uri.UriSchemeHttps) ||
                !string.IsNullOrEmpty(endereco.UserInfo))
            {
                _erro.Text = "Informe um endereço HTTP ou HTTPS completo.";
                return;
            }
            if (codigo.Length < 4)
            {
                _erro.Text = "Informe o código de instalação gerado no painel.";
                return;
            }

            string acao = _conectar.Text;
            _conectando = true;
            _servidor.Enabled = _codigo.Enabled = _conectar.Enabled = false;
            ((Control)CancelButton).Enabled = false;
            _conectar.Text = "Conectando...";
            _erro.Text = "";

            try
            {
                int r = await System.Threading.Tasks.Task.Run(() => Comandos.Registrar(servidor, codigo));

                // 0 = registrado; 3 = pendente (o serviço tenta de novo).
                if (r == 0 || r == 3)
                {
                    _conectando = false;
                    DialogResult = DialogResult.OK;
                    Close();
                    return;
                }

                _erro.Text = "Não foi possível conectar. Confira o endereço, "
                           + "se o servidor está no ar, e se o código ainda vale.";
            }
            catch (Exception ex)
            {
                _erro.Text = "Falha: " + ex.Message;
            }
            finally
            {
                _conectando = false;
                if (!IsDisposed)
                {
                    _servidor.Enabled = _codigo.Enabled = _conectar.Enabled = true;
                    ((Control)CancelButton).Enabled = true;
                    _conectar.Text = acao;
                }
            }
        }
    }

    /// <summary>Painel local de comunicação e inventário.</summary>
    public class JanelaStatus : Form
    {
        private readonly Label _servico;
        private readonly Label _situacao;
        private readonly Label _explicacao;
        private readonly Label _servidor;
        private readonly Label _ativo;
        private readonly Label _ultima;
        private readonly Label _tentativa;
        private readonly TextBox _diagnostico;
        private readonly Button _sincronizar;
        private readonly Button _configurar;
        private string _falhaManual;
        private string _tentativaAoSolicitar;
        private DateTime _solicitadoEm;
        private bool _sincronizando;

        public JanelaStatus(Action abrirConfiguracao)
        {
            Tema.PrepararJanela(this, "Agente Nexus", new Size(656, 465));
            MinimumSize = Size;
            MaximizeBox = false;

            var layout = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 1, RowCount = 5 };
            layout.RowStyles.Add(new RowStyle(SizeType.Absolute, 78));
            layout.RowStyles.Add(new RowStyle(SizeType.Absolute, 94));
            layout.RowStyles.Add(new RowStyle(SizeType.Absolute, 139));
            layout.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            layout.RowStyles.Add(new RowStyle(SizeType.Absolute, 60));
            layout.Controls.Add(Tema.CriarCabecalho("Agente Nexus", Environment.MachineName), 0, 0);

            var resumo = new Cartao { Dock = DockStyle.Fill, Margin = new Padding(22, 10, 22, 0),
                Padding = new Padding(16, 6, 16, 6), Cor = Tema.PrimarioClaro };
            _servico = new Label { Dock = DockStyle.Top, Height = 18, Font = Tema.Negrito, BackColor = Color.Transparent };
            _situacao = new Label { Dock = DockStyle.Top, Height = 28, Font = Tema.Titulo, BackColor = Color.Transparent };
            _explicacao = new Label { Dock = DockStyle.Fill, Font = Tema.Normal, ForeColor = Tema.TextoSuave, BackColor = Color.Transparent };
            resumo.Controls.Add(_explicacao);
            resumo.Controls.Add(_situacao);
            resumo.Controls.Add(_servico);
            layout.Controls.Add(resumo, 0, 1);

            var dados = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 2, RowCount = 2, Margin = new Padding(16, 8, 16, 1) };
            dados.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 50));
            dados.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 50));
            dados.RowStyles.Add(new RowStyle(SizeType.Percent, 50));
            dados.RowStyles.Add(new RowStyle(SizeType.Percent, 50));
            dados.Controls.Add(CampoStatus("Servidor", out _servidor), 0, 0);
            dados.Controls.Add(CampoStatus("Ativo vinculado", out _ativo), 1, 0);
            dados.Controls.Add(CampoStatus("Último envio bem-sucedido", out _ultima), 0, 1);
            dados.Controls.Add(CampoStatus("Última tentativa", out _tentativa), 1, 1);
            layout.Controls.Add(dados, 0, 2);

            var detalhes = new Cartao { Dock = DockStyle.Fill, Margin = new Padding(22, 6, 22, 0), Padding = new Padding(14, 8, 14, 8) };
            var tituloDetalhes = new Label { Text = "Diagnóstico", Dock = DockStyle.Top, Height = 22, Font = Tema.Negrito,
                ForeColor = Tema.Texto, BackColor = Color.Transparent };
            _diagnostico = new TextBox { Dock = DockStyle.Fill, Multiline = true, ReadOnly = true, ScrollBars = ScrollBars.Vertical,
                AccessibleName = "Diagnóstico", BackColor = Color.White, BorderStyle = BorderStyle.None, ForeColor = Tema.TextoSuave };
            detalhes.Controls.Add(_diagnostico);
            detalhes.Controls.Add(tituloDetalhes);
            layout.Controls.Add(detalhes, 0, 3);

            var acoes = new FlowLayoutPanel { Dock = DockStyle.Fill, FlowDirection = FlowDirection.RightToLeft,
                WrapContents = false, Margin = new Padding(22, 10, 22, 10), Padding = Padding.Empty };
            _sincronizar = new Botao { Text = "Sincronizar agora", Width = 172, Margin = Padding.Empty };
            _configurar = new Botao { Text = "Configurar conexão", Width = 172, Preenchido = false, Margin = new Padding(0, 0, 8, 0) };
            _configurar.Click += (s, e) => { abrirConfiguracao(); Recarregar(); };
            _sincronizar.Click += (s, e) => Sincronizar();
            acoes.Controls.Add(_sincronizar);
            acoes.Controls.Add(_configurar);
            layout.Controls.Add(acoes, 0, 4);
            Controls.Add(layout);
            ActiveControl = _configurar;

            Recarregar();
        }

        private static Control CampoStatus(string titulo, out Label valor)
        {
            var painel = new Cartao { Dock = DockStyle.Fill, Margin = new Padding(6, 4, 6, 4), Padding = new Padding(14, 8, 14, 6) };
            valor = new Label { Dock = DockStyle.Fill, AutoEllipsis = true, ForeColor = Tema.Texto, Font = Tema.Negrito,
                AccessibleName = titulo, BackColor = Color.Transparent };
            painel.Controls.Add(valor);
            painel.Controls.Add(new Label { Text = titulo, Dock = DockStyle.Top, Height = 20,
                ForeColor = Tema.TextoSuave, Font = Tema.Pequena, BackColor = Color.Transparent });
            return painel;
        }

        private async void Sincronizar()
        {
            if (_sincronizando) return;
            _sincronizando = true;
            _falhaManual = null;
            _sincronizar.Enabled = _configurar.Enabled = false;
            _sincronizar.Text = "Sincronizando…";
            _diagnostico.Text = "Solicitando a coleta ao serviço…";
            try
            {
                var anterior = EstadoLocal.Ler().UltimoEnvio;
                await System.Threading.Tasks.Task.Run(() =>
                {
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
                if (!IsDisposed)
                {
                    _sincronizar.Text = "Sincronizar agora";
                    _sincronizando = false;
                    _configurar.Enabled = true;
                    Recarregar();
                }
            }
        }

        public void Recarregar()
        {
            Recarregar(EstadoServico.Consultar(), CanalLocal.Status(), EstadoLocal.Ler());
        }

        internal void Recarregar(ServiceControllerStatus? servico, StatusVinculo estadoVinculo, EstadoLocal est)
        {
            _servico.Text = "Serviço do Windows · " + EstadoServico.Rotulo(servico);
            var cfg = string.IsNullOrEmpty(estadoVinculo.Servidor) ? null : estadoVinculo;
            _servidor.Text = estadoVinculo.Erro != null ? "Indisponível" : cfg == null ? "Não configurado" : cfg.Servidor;
            _ativo.Text = estadoVinculo.Erro != null ? "Indisponível" : cfg == null ? "Não vinculado"
                : cfg.AtivoId <= 0 || cfg.RegistroPendente ? "Aguardando vínculo" : "#" + cfg.AtivoId;
            _ultima.Text = Quando(est.UltimoSucesso);
            _tentativa.Text = Quando(est.UltimoEnvio);

            if (servico == ServiceControllerStatus.Stopped)
                MostrarSituacao("Coleta parada", "O serviço está parado no Windows.", Tema.Ambar);
            else if (estadoVinculo.Erro != null)
                MostrarSituacao("Configuração indisponível", estadoVinculo.Erro, Tema.Vermelho);
            else if (cfg == null)
                MostrarSituacao("Não configurado", "Informe o servidor e o código de instalação.", Tema.Ambar);
            else if (cfg.RegistroPendente)
                MostrarSituacao("Aguardando vínculo", "O serviço tenta vincular esta máquina automaticamente.", Tema.Ambar);
            else if (string.IsNullOrEmpty(est.UltimoEnvio))
                MostrarSituacao("Aguardando primeiro envio", "O serviço enviará o inventário automaticamente.", Tema.Ambar);
            else if (est.Ok)
                MostrarSituacao("Último envio concluído", "O agente se comunicou com o Nexus na data exibida abaixo.", Tema.Verde);
            else
                MostrarSituacao("Último envio falhou", "O agente tentará novamente no próximo ciclo.", Tema.Vermelho);

            if (_sincronizando) return;
            bool aguardando = _solicitadoEm != default(DateTime) && est.UltimoEnvio == _tentativaAoSolicitar
                && DateTime.UtcNow - _solicitadoEm < TimeSpan.FromSeconds(30);
            if (!aguardando) _solicitadoEm = default(DateTime);
            if (_falhaManual != null)
                _diagnostico.Text = _falhaManual;
            else if (aguardando)
                _diagnostico.Text = "Coleta solicitada ao serviço. Aguardando atualização do último envio.";
            else if (estadoVinculo.Erro != null)
                _diagnostico.Text = estadoVinculo.Erro;
            else if (!est.Ok && !string.IsNullOrWhiteSpace(est.Mensagem))
                _diagnostico.Text = est.Mensagem;
            else
                _diagnostico.Text = _falhaManual ?? "Nenhuma falha registrada no último envio.";
            _sincronizar.Enabled = !aguardando && cfg != null && estadoVinculo.Erro == null && servico == ServiceControllerStatus.Running;
        }

        private void MostrarSituacao(string titulo, string descricao, Color cor)
        {
            var resumo = (Cartao)_situacao.Parent;
            var fundo = cor == Tema.Verde ? Tema.PrimarioClaro : cor == Tema.Vermelho
                ? Color.FromArgb(252, 235, 232) : Color.FromArgb(252, 242, 220);
            if (resumo.Cor != fundo)
            {
                resumo.Cor = fundo;
                resumo.Invalidate(true);
            }
            _situacao.Text = titulo;
            _situacao.ForeColor = cor;
            _explicacao.Text = descricao;
        }

        private static string Quando(string iso)
        {
            DateTime quando;
            if (string.IsNullOrEmpty(iso)) return "Sem registro";
            return DateTime.TryParse(iso, out quando) ? quando.ToLocalTime().ToString("dd/MM/yyyy HH:mm:ss") : iso;
        }
    }


    /// <summary>Pedido de senha para encerrar o agente.</summary>
    public class JanelaSenha : Form
    {
        private readonly Campo _senha;
        private readonly Func<string, bool> _verificar;
        private bool _validando;
        private readonly Label _erro;

        public JanelaSenha() : this("Encerrar o agente", "Encerrar", CanalLocal.ValidarSenha)
        {
        }

        internal JanelaSenha(string tituloJanela, string acao, Func<string, bool> verificar)
        {
            _verificar = verificar;
            Tema.PrepararJanela(this, "Agente Nexus", new Size(460, 266));
            FormBorderStyle = FormBorderStyle.FixedDialog;
            StartPosition = FormStartPosition.CenterParent;
            MaximizeBox = MinimizeBox = false;
            var cabecalho = Tema.CriarCabecalho(tituloJanela, Environment.MachineName);
            cabecalho.Dock = DockStyle.Top;
            cabecalho.Height = 78;
            var sub = new Label
            {
                Text = "Senha do agente definida em Administração → Sistema → Agente Nexus.",
                Font = Tema.Pequena, ForeColor = Tema.TextoSuave,
                Left = 22, Top = 94, Width = 416, Height = 34,
            };

            _senha = new Campo(true) { Left = 22, Top = 130, Width = 416 };
            _senha.Caixa.AccessibleName = "Senha do agente";

            _erro = new Label
            {
                Text = "",
                Font = Tema.Pequena,
                ForeColor = Tema.Vermelho,
                Left = 22, Top = 177, Width = 416, Height = 34,
            };

            var sair = new Botao { Text = acao, Left = 293, Top = 216, Width = 145 };
            sair.Click += (s, e) => Confirmar();

            var cancelar = new Botao
            {
                Text = "Cancelar", Preenchido = false,
                Left = 138, Top = 216, Width = 145,
                DialogResult = DialogResult.Cancel,
            };

            Controls.AddRange(new Control[] { cabecalho, sub, _senha, _erro, cancelar, sair });
            AcceptButton = sair;
            CancelButton = cancelar;

            FormClosing += (s, e) => { if (_validando && e.CloseReason == CloseReason.UserClosing) e.Cancel = true; };
            Shown += (s, e) => _senha.Caixa.Focus();
        }

        private async void Confirmar()
        {
            if (_validando) return;
            string senha = _senha.Text;
            var confirmar = (Control)AcceptButton;
            var cancelar = (Control)CancelButton;
            _validando = true;
            _senha.Enabled = confirmar.Enabled = cancelar.Enabled = false;
            _erro.ForeColor = Tema.TextoSuave;
            _erro.Text = "Validando senha…";
            bool autorizada = false;
            try
            {
                autorizada = await System.Threading.Tasks.Task.Run(() => _verificar(senha));
            }
            finally
            {
                _validando = false;
                if (!IsDisposed)
                {
                    _senha.Enabled = confirmar.Enabled = cancelar.Enabled = true;
                    if (autorizada)
                        DialogResult = DialogResult.OK;
                    else
                    {
                        _erro.ForeColor = Tema.Vermelho;
                        _erro.Text = "Senha incorreta ou servidor indisponível.";
                        _senha.Caixa.Clear();
                        _senha.Caixa.Focus();
                    }
                }
            }
        }
    }


    internal static class EstadoServico
    {
        internal static ServiceControllerStatus? Consultar()
        {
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

    /// <summary>Ícone ao lado do relógio.</summary>
    public class Bandeja : IDisposable
    {
        private readonly NotifyIcon _icone;
        private readonly Timer _relogio;
        private readonly Timer _primeiroUso;
        private JanelaStatus _janela;

        public Bandeja(System.Threading.EventWaitHandle abrirPainel)
        {
            _icone = new NotifyIcon
            {
                Icon = Icones.Criar(),
                Text = "Nexus Agente",
                Visible = true,
            };

            var menu = new ContextMenuStrip();
            menu.Items.Add("Abrir painel", null, (s, e) => AbrirStatus());
            menu.Items.Add("Confirmar termo de entrega", null, (s, e) => ConfirmarTermoEntrega());
            menu.Items.Add("Configurar conexão", null, (s, e) => AbrirConfiguracao());
            var iniciar = menu.Items.Add("Iniciar serviço", null, async (s, e) =>
            {
                try
                {
                    int resultado = await System.Threading.Tasks.Task.Run(() => Privilegio.ExecutarElevado("iniciar-servico"));
                    if (resultado != 0 && resultado != 3)
                        MessageBox.Show("O Windows não concluiu a inicialização do serviço.", "Agente Nexus");
                }
                catch (Exception)
                {
                    MessageBox.Show("Não foi possível iniciar o serviço do Agente Nexus.", "Agente Nexus");
                }
                AtualizarIcone();
            });
            menu.Opening += (s, e) => iniciar.Visible = EstadoServico.Consultar() == ServiceControllerStatus.Stopped;
            menu.Items.Add(new ToolStripSeparator());
            menu.Items.Add("Sair", null, (s, e) =>
            {
                // Confirmacao: o agente deixa de reportar enquanto estiver
                // fechado, e um clique acidental e silencioso demais.
                // Senha definida no painel. Sem senha configurada, o servidor
                // libera e a janela ainda pede confirmacao.
                //
                // Encerrar agora PARA TAMBEM o servico: a maquina deixa de
                // reportar ate alguem abrir o agente de novo.
                using (var pedido = new JanelaSenha())
                {
                    if (pedido.ShowDialog() == DialogResult.OK) Encerrar();
                }
            });
            _icone.ContextMenuStrip = menu;
            _icone.DoubleClick += (s, e) => AbrirStatus();

            _relogio = new Timer { Interval = 30000 };
            _relogio.Tick += (s, e) => AtualizarIcone();
            _relogio.Start();

            // O atalho do Menu Iniciar ativa o painel da bandeja da própria sessão.
            _primeiroUso = new Timer { Interval = 350 };
            _primeiroUso.Tick += (s, e) =>
            {
                if (abrirPainel.WaitOne(0)) AbrirStatus();
            };
            _primeiroUso.Start();

            AtualizarIcone();
        }

        private void AtualizarIcone()
        {
            var servico = EstadoServico.Consultar();
            _icone.Text = "Nexus Agente — serviço: " + EstadoServico.Rotulo(servico);
            if (_janela != null && _janela.Visible)
                _janela.Recarregar(servico, CanalLocal.Status(), EstadoLocal.Ler());
        }

        private void AbrirStatus()
        {
            if (_janela == null || _janela.IsDisposed) _janela = new JanelaStatus(AbrirConfiguracao);
            else _janela.Recarregar();
            _janela.Show();
            if (_janela.WindowState == FormWindowState.Minimized)
                _janela.WindowState = FormWindowState.Normal;
            _janela.Activate();
        }

        private void ConfirmarTermoEntrega()
        {
            var status = CanalLocal.Status();
            Uri destino;
            if (status.Erro != null || status.AtivoId <= 0 || !Uri.TryCreate(status.Servidor, UriKind.Absolute, out destino)
                || destino.Scheme != Uri.UriSchemeHttps)
            {
                MessageBox.Show("Vincule este agente ao endereço HTTPS do Nexus para confirmar a entrega.", "Termo de entrega");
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
                    MessageBox.Show("Abra a bandeja na sua sessão de rede do Windows.", "Termo de entrega");
                    return;
                }
            }

            using (var janela = new Form { Text = "Confirmar termo de entrega", Icon = Icones.Criar(), StartPosition = FormStartPosition.CenterScreen,
                ClientSize = new Size(410, 225), MinimumSize = new Size(355, 235), Font = Tema.Normal, BackColor = Tema.Superficie })
            {
                var painel = new TableLayoutPanel { Dock = DockStyle.Fill, Padding = new Padding(18), ColumnCount = 1, AutoScroll = true };
                var codigo = new TextBox { MaxLength = 10, CharacterCasing = CharacterCasing.Upper, Dock = DockStyle.Top };
                var aviso = new Label { Text = "", AutoSize = true, MaximumSize = new Size(355, 0), ForeColor = Tema.TextoSuave };
                var confirmar = new Button { Text = "Confirmar neste PC", AutoSize = true };
                bool enviando = false;
                painel.Controls.Add(new Label { Text = "Sessão do Windows: " + identidade, AutoSize = true, Font = Tema.Negrito });
                painel.Controls.Add(new Label { Text = "Informe o código de 10 caracteres exibido no Nexus.", AutoSize = true });
                painel.Controls.Add(codigo);
                painel.Controls.Add(confirmar);
                painel.Controls.Add(aviso);
                janela.Controls.Add(painel);
                janela.AcceptButton = confirmar;
                janela.FormClosing += (s, e) => { if (enviando) e.Cancel = true; };
                confirmar.Click += async (s, e) =>
                {
                    string valor = codigo.Text.Trim().ToUpperInvariant();
                    if (!Regex.IsMatch(valor, @"^[A-Z2-9]{10}$"))
                    {
                        aviso.Text = "Confira o código exibido no Nexus.";
                        return;
                    }
                    enviando = true;
                    codigo.Enabled = confirmar.Enabled = false;
                    aviso.Text = "Confirmando no Nexus...";
                    try
                    {
                        if (!await System.Threading.Tasks.Task.Run(() => CanalLocal.EnviarTermo(valor)))
                            throw new InvalidOperationException();
                        enviando = false;
                        janela.DialogResult = DialogResult.OK;
                    }
                    catch (Exception)
                    {
                        aviso.Text = "O Nexus não aceitou a confirmação. Confira o código, a sessão do Windows e a conexão.";
                        enviando = false;
                        codigo.Enabled = confirmar.Enabled = true;
                    }
                };
                if (janela.ShowDialog() == DialogResult.OK)
                    MessageBox.Show("Confirmação recebida. O termo foi enviado ao Nexus.", "Termo de entrega");
            }
        }

        private bool _configurando;

        private void AbrirConfiguracao()
        {
            if (_configurando) return;
            _configurando = true;
            try
            {
                int resultado = Privilegio.ExecutarElevado("configurar");
                if (resultado != 0 && resultado != 3)
                    MessageBox.Show("Não foi possível abrir as configurações do agente.", "Nexus Agente");
                AtualizarIcone();
            }
            catch (Exception)
            {
                MessageBox.Show("Não foi possível abrir as configurações do agente.", "Nexus Agente");
            }
            finally
            {
                _configurando = false;
            }
        }

        /// <summary>
        /// Encerra a bandeja **e** o servico.
        ///
        /// ## Por que parar o servico
        ///
        /// Sem isto, fechar o icone nao para a coleta — e o tecnico acredita
        /// que parou. A parada pede elevação quando necessário.
        ///
        /// Se a parada falhar (servico ja parado, politica), a bandeja sai
        /// mesmo assim: nao poder fechar a janela por causa disso seria pior.
        /// </summary>
        private void Encerrar()
        {
            try
            {
                int resultado = Privilegio.ExecutarElevado("parar-servico");
                if (resultado == 3) return;
                if (resultado != 0) throw new InvalidOperationException("O Windows não concluiu a parada do serviço.");
            }
            catch (Exception ex)
            {
                // Sem elevacao o agente nao para o servico. Avisar e melhor
                // que fechar em silencio e deixar a coleta rodando.
                MessageBox.Show(
                    "O servico nao pode ser parado sem privilegio de administrador." +
                    Environment.NewLine + Environment.NewLine +
                    "A coleta continua. A bandeja sera encerrada." +
                    Environment.NewLine + Environment.NewLine +
                    "Detalhe: " + ex.Message,
                    "Nexus Agente", MessageBoxButtons.OK, MessageBoxIcon.Warning);
            }

            _relogio.Stop();
            _icone.Visible = false;
            Application.Exit();
        }

        public void Dispose()
        {
            _relogio.Dispose();
            _primeiroUso.Dispose();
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
                    System.Threading.EventResetMode.AutoReset, @"Local\NexusAgente.AbrirPainel", out primeira))
                {
                    if (!primeira)
                    {
                        if (!logon) abrirPainel.Set();
                        return 0;
                    }

                    Application.EnableVisualStyles();
                    Application.SetCompatibleTextRenderingDefault(false);

                    using (var bandeja = new Bandeja(abrirPainel))
                        Application.Run();
                }
                return 0;
            }
            catch (Exception) { return 1; }
        }
    }
}
