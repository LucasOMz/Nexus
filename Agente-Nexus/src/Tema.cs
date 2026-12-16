using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.IO;
using System.Text;
using System.Web.Script.Serialization;
using System.Windows.Forms;

namespace AgenteNexus
{
    /// <summary>Paleta e componentes das janelas do Agente Nexus.</summary>
    public static class Tema
    {
        public static readonly Color Cabecalho = Color.FromArgb(17, 42, 34);
        public static readonly Color Primario = Color.FromArgb(8, 107, 65);
        public static readonly Color PrimarioClaro = Color.FromArgb(225, 244, 234);
        public static readonly Color Superficie = Color.FromArgb(242, 245, 242);
        public static readonly Color Cartao = Color.White;
        public static readonly Color Texto = Color.FromArgb(21, 34, 27);
        public static readonly Color TextoSuave = Color.FromArgb(68, 82, 73);
        public static readonly Color Borda = Color.FromArgb(116, 130, 121);
        public static readonly Color Verde = Color.FromArgb(8, 107, 65);
        public static readonly Color Ambar = Color.FromArgb(132, 83, 0);
        public static readonly Color Vermelho = Color.FromArgb(163, 36, 30);

        public static Font Titulo = new Font("Segoe UI Semibold", 15f);
        public static Font Normal = new Font("Segoe UI", 9.75f);
        public static Font Pequena = new Font("Segoe UI", 8.75f);

        /// <summary>Fonte em negrito, derivada da normal.</summary>
        public static Font Negrito = new Font("Segoe UI Semibold", 9.75f);

        public static void PrepararJanela(Form janela, string titulo, Size tamanho)
        {
            janela.Text = titulo;
            janela.Icon = Icones.Criar();
            janela.AutoScaleDimensions = new SizeF(96F, 96F);
            janela.AutoScaleMode = AutoScaleMode.Dpi;
            janela.Font = Normal;
            janela.BackColor = Superficie;
            janela.ClientSize = tamanho;
            janela.StartPosition = FormStartPosition.CenterScreen;
        }

        public static Panel CriarCabecalho(string titulo, string subtitulo)
        {
            var painel = new TableLayoutPanel
            {
                Dock = DockStyle.Fill, Margin = Padding.Empty,
                Padding = new Padding(20, 14, 20, 13),
                BackColor = Cabecalho, ColumnCount = 2, RowCount = 2,
            };
            painel.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 58));
            painel.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
            painel.RowStyles.Add(new RowStyle(SizeType.Percent, 58));
            painel.RowStyles.Add(new RowStyle(SizeType.Percent, 42));
            var marca = new PictureBox
            {
                Dock = DockStyle.Fill, Margin = new Padding(0, 0, 10, 0),
                Image = Icones.Logo, SizeMode = PictureBoxSizeMode.Zoom,
            };
            painel.Controls.Add(marca, 0, 0);
            painel.SetRowSpan(marca, 2);
            painel.Controls.Add(new Label
            {
                Text = titulo, Dock = DockStyle.Fill, Margin = Padding.Empty,
                TextAlign = ContentAlignment.BottomLeft, Font = Titulo, ForeColor = Color.White,
            }, 1, 0);
            painel.Controls.Add(new Label
            {
                Text = subtitulo, Dock = DockStyle.Fill, Margin = Padding.Empty, AutoEllipsis = true,
                Font = Pequena, ForeColor = Color.FromArgb(207, 232, 218),
            }, 1, 1);
            return painel;
        }
    }

    /// <summary>Painel com cantos arredondados e cor de fundo própria.</summary>
    public class Cartao : Panel
    {
        public int Raio { get; set; }
        public Color Cor { get; set; }

        public Cartao()
        {
            Raio = 14;
            Cor = Tema.Cartao;
            SetStyle(ControlStyles.AllPaintingInWmPaint | ControlStyles.OptimizedDoubleBuffer
                     | ControlStyles.UserPaint | ControlStyles.ResizeRedraw, true);
            BackColor = Tema.Superficie;
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            // Limpar antes de desenhar. Sem isto, o quadro anterior fica na
            // tela e aparece um "fantasma" do conteúdo antigo — foi o que
            // duplicou o botão na janela de status.
            e.Graphics.Clear(BackColor);
            e.Graphics.SmoothingMode = SmoothingMode.AntiAlias;

            var area = new Rectangle(0, 0, Width - 1, Height - 1);
            using (var caminho = Arredondado(area, Raio))
            using (var pincel = new SolidBrush(Cor))
            using (var caneta = new Pen(Color.FromArgb(30, Tema.Borda)))
            {
                e.Graphics.FillPath(pincel, caminho);
                e.Graphics.DrawPath(caneta, caminho);
            }

            base.OnPaint(e);
        }

        /// <summary>Caminho com cantos arredondados.</summary>
        public static GraphicsPath Arredondado(Rectangle r, int raio)
        {
            var caminho = new GraphicsPath();
            int d = Math.Max(1, Math.Min(raio * 2, Math.Min(r.Width, r.Height)));

            caminho.AddArc(r.X, r.Y, d, d, 180, 90);
            caminho.AddArc(r.Right - d, r.Y, d, d, 270, 90);
            caminho.AddArc(r.Right - d, r.Bottom - d, d, d, 0, 90);
            caminho.AddArc(r.X, r.Bottom - d, d, d, 90, 90);
            caminho.CloseFigure();
            return caminho;
        }
    }

    /// <summary>Botão preenchido, com cantos arredondados.</summary>
    public class Botao : Button
    {
        public bool Preenchido { get; set; }
        public Color CorFundo { get; set; }

        public Botao()
        {
            Preenchido = true;
            CorFundo = Tema.Primario;
            FlatStyle = FlatStyle.Flat;
            FlatAppearance.BorderSize = 0;
            Font = Tema.Negrito;
            Height = 40;
            Cursor = Cursors.Hand;
            SetStyle(ControlStyles.AllPaintingInWmPaint | ControlStyles.OptimizedDoubleBuffer
                     | ControlStyles.UserPaint | ControlStyles.ResizeRedraw, true);
            BackColor = Tema.Superficie;
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            e.Graphics.Clear(BackColor);
            e.Graphics.SmoothingMode = SmoothingMode.AntiAlias;

            var area = new Rectangle(0, 0, Width - 1, Height - 1);
            using (var caminho = Cartao.Arredondado(area, 10))
            {
                if (Preenchido)
                {
                    using (var pincel = new SolidBrush(Enabled ? CorFundo : Color.FromArgb(80, CorFundo)))
                        e.Graphics.FillPath(pincel, caminho);
                }
                else
                {
                    using (var caneta = new Pen(Tema.Primario, 1.4f))
                        e.Graphics.DrawPath(caneta, caminho);
                }
            }

            TextRenderer.DrawText(
                e.Graphics, Text, Font, area,
                Enabled ? (Preenchido ? Color.White : Tema.Primario) : Tema.TextoSuave,
                TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter);
            if (Focused && ShowFocusCues)
            {
                area.Inflate(-5, -5);
                ControlPaint.DrawFocusRectangle(e.Graphics, area,
                    Preenchido ? Color.White : Tema.Primario, Preenchido ? CorFundo : BackColor);
            }
        }
    }

    /// <summary>Campo de texto com moldura arredondada.</summary>
    public class Campo : Panel
    {
        public readonly TextBox Caixa;

        public Campo(bool senha)
        {
            Height = 42;
            BackColor = Tema.Superficie;

            Caixa = new TextBox
            {
                BorderStyle = BorderStyle.None,
                Font = Tema.Normal,
                ForeColor = Tema.Texto,
                BackColor = Tema.Cartao,
                Left = 14,
                Top = 12,
                Width = Width - 28,
                Anchor = AnchorStyles.Left | AnchorStyles.Right | AnchorStyles.Top,
            };
            if (senha) Caixa.UseSystemPasswordChar = true;
            Caixa.Enter += (s, e) => Invalidate();
            Caixa.Leave += (s, e) => Invalidate();

            Controls.Add(Caixa);
            SetStyle(ControlStyles.AllPaintingInWmPaint | ControlStyles.OptimizedDoubleBuffer
                     | ControlStyles.UserPaint | ControlStyles.ResizeRedraw, true);
        }

        public override string Text
        {
            get { return Caixa.Text; }
            set { Caixa.Text = value; }
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            e.Graphics.Clear(BackColor);
            e.Graphics.SmoothingMode = SmoothingMode.AntiAlias;
            var area = new Rectangle(0, 0, Width - 1, Height - 1);
            using (var caminho = Cartao.Arredondado(area, 12))
            using (var pincel = new SolidBrush(Tema.Cartao))
            using (var caneta = new Pen(Caixa.Focused ? Tema.Primario : Color.FromArgb(60, Tema.Borda),
                                        Caixa.Focused ? 1.8f : 1f))
            {
                e.Graphics.FillPath(pincel, caminho);
                e.Graphics.DrawPath(caneta, caminho);
            }
        }
    }

    /// <summary>Marca incorporada ao executável e compartilhada pela bandeja.</summary>
    public static class Icones
    {
        private static readonly Icon Marca =
            CarregarIcone();

        public static readonly Image Logo = CarregarLogo();

        private static Icon CarregarIcone()
        {
            using (var fonte = typeof(Icones).Assembly.GetManifestResourceStream("Nexus.ico"))
            using (var ico = new Icon(fonte))
                return (Icon)ico.Clone();
        }

        private static Image CarregarLogo()
        {
            using (var fonte = typeof(Icones).Assembly.GetManifestResourceStream("Nexus.png"))
            using (var imagem = Image.FromStream(fonte))
                return new Bitmap(imagem);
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
