"""Janela do Agente Nexus no Linux (GTK 3), no mesmo visual de vidro do agente Windows.

Uma tela só: situação, dados da coleta, conexão com o Nexus e diagnóstico.
A janela só conversa com o serviço pelo socket local; a configuração passa
por pkexec, porque cria a chave do dispositivo do serviço.
"""
import json
import subprocess
import threading
from datetime import datetime

import gi
gi.require_version('Gtk', '3.0')
gi.require_version('Gdk', '3.0')
gi.require_version('GdkPixbuf', '2.0')
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk
from .client import call
from . import VERSION

ICONE = '/usr/share/icons/hicolor/256x256/apps/nexus-agente.png'

# Paleta do Nexus: mesmas cores do Tema.xaml do agente Windows.
CSS = b'''
window.nexus { background-color: #5CC69A; }
.fundo {
  background-color: #5CC69A;
  background-image:
    radial-gradient(circle farthest-side at 8% 6%, rgba(255,255,255,0.85), rgba(255,255,255,0) 60%),
    radial-gradient(circle farthest-side at 98% 100%, rgba(11,122,75,0.55), rgba(11,122,75,0) 70%),
    radial-gradient(circle farthest-side at 70% 30%, rgba(108,203,159,0.55), rgba(108,203,159,0) 55%),
    linear-gradient(135deg, #DDFCEC 0%, #A6EECB 38%, #5CC69A 72%, #1E865E 100%);
}
window.nexus, .fundo { color: #0D2A1F; font-family: "Segoe UI", "Inter", "Cantarell", sans-serif; }
.corpo { padding: 22px 26px 18px 26px; }
.pilula {
  background-color: rgba(255,255,255,0.62);
  border: 1px solid rgba(255,255,255,0.85);
  border-radius: 999px;
  padding: 7px 16px 7px 8px;
  box-shadow: 0 6px 18px rgba(13,42,31,0.10);
}
.marca { font-weight: 700; font-size: 13px; letter-spacing: 1px; }
.vidro {
  background-color: rgba(255,255,255,0.56);
  border: 1px solid rgba(255,255,255,0.80);
  border-radius: 20px;
  padding: 20px 22px;
  box-shadow: 0 10px 28px rgba(13,42,31,0.12);
}
.sobrelinha { color: #436B5A; font-size: 10.5px; font-weight: 700; letter-spacing: 1.4px; }
.manchete { font-size: 25px; font-weight: 800; color: #0D2A1F; }
.texto { color: #2A5040; font-size: 13px; }
.mudo { color: #436B5A; font-size: 11.5px; }
.valor { color: #0D2A1F; font-size: 14.5px; font-weight: 700; }
.glifo { color: #0B7A4B; font-size: 15px; font-weight: 700; }
.ponto { border-radius: 999px; min-width: 8px; min-height: 8px; }
.ponto.bom { background-color: #12A05E; }
.ponto.aviso { background-color: #D08A14; }
.ponto.perigo { background-color: #D6334B; }
.selo { border-radius: 999px; min-width: 58px; min-height: 58px; font-size: 26px; font-weight: 800; color: white; }
.selo.bom { background-image: linear-gradient(135deg, #2BC27F, #0B7A4B); box-shadow: 0 8px 20px rgba(11,122,75,0.35); }
.selo.aviso { background-image: linear-gradient(135deg, #F2B544, #C27A0E); box-shadow: 0 8px 20px rgba(194,122,14,0.30); }
.selo.perigo { background-image: linear-gradient(135deg, #F06A7D, #C42640); box-shadow: 0 8px 20px rgba(196,38,64,0.30); }
button {
  background-image: none;
  background-color: rgba(255,255,255,0.55);
  border: 1px solid rgba(13,42,31,0.12);
  border-radius: 12px;
  padding: 9px 18px;
  color: #0D2A1F;
  font-weight: 600;
  box-shadow: none;
  text-shadow: none;
  -gtk-icon-shadow: none;
}
button:hover { background-color: rgba(255,255,255,0.80); }
button.primario {
  background-image: linear-gradient(180deg, #129056, #0B7A4B);
  border-color: #075C38;
  color: white;
}
button.primario:hover { background-image: linear-gradient(180deg, #18A062, #0E8752); }
button.fantasma { background-color: transparent; border-color: transparent; color: #0B7A4B; }
button.fantasma:hover { background-color: rgba(255,255,255,0.45); }
button:disabled { background-image: none; background-color: rgba(255,255,255,0.35); color: rgba(13,42,31,0.40); border-color: rgba(13,42,31,0.08); box-shadow: none; }
button label { color: inherit; }
entry {
  background-color: rgba(255,255,255,0.72);
  background-image: none;
  border: 1px solid rgba(13,42,31,0.14);
  border-radius: 11px;
  min-height: 38px;
  padding: 0 12px;
  color: #0D2A1F;
  box-shadow: none;
}
entry:focus { border-color: #0B7A4B; box-shadow: 0 0 0 3px rgba(11,122,75,0.18); }
.nota { border-radius: 12px; padding: 10px 14px; font-size: 12.5px; }
.nota.info { background-color: rgba(255,255,255,0.55); color: #2A5040; }
.nota.ok { background-color: rgba(18,160,94,0.16); color: #075C38; }
.nota.aviso { background-color: rgba(208,138,20,0.18); color: #7A4C05; }
.nota.erro { background-color: rgba(214,51,75,0.15); color: #8E1C2E; }
.rodape { color: rgba(13,42,31,0.62); font-size: 11.5px; }
.rodape.claro { color: rgba(255,255,255,0.92); }
separator { background-color: rgba(13,42,31,0.10); min-height: 1px; }
.conferencia { font-family: "Cascadia Mono", "JetBrains Mono", "DejaVu Sans Mono", monospace;
  font-size: 36px; font-weight: 800; color: #0D2A1F; }
.etapa { border-radius: 999px; padding: 4px 12px; font-size: 12px; font-weight: 700; }
.etapa.feita { background-color: #12A05E; color: white; }
.etapa.agora { background-color: #C27A0E; color: white; }
.etapa.erro { background-color: #C42640; color: white; }
.etapa.depois { background-color: rgba(255,255,255,0.55); color: #436B5A; }
.selo.espera { background-image: linear-gradient(135deg, #F2B544, #C27A0E); box-shadow: 0 8px 20px rgba(194,122,14,0.30); }
'''


def label(text='', style=None, wrap=True, selectable=False):
    item = Gtk.Label(label=text, xalign=0)
    item.set_line_wrap(wrap)
    item.set_selectable(selectable)
    item.set_can_focus(False)  # selecionável com o mouse, sem roubar o foco ao abrir
    for nome in (style or '').split():
        item.get_style_context().add_class(nome)
    return item


def box(vertical=True, spacing=8, style=None):
    item = Gtk.Box(orientation=Gtk.Orientation.VERTICAL if vertical else Gtk.Orientation.HORIZONTAL, spacing=spacing)
    for nome in (style or '').split():
        item.get_style_context().add_class(nome)
    return item


def vertical(spacing=8, style=None):
    """Compatibilidade com o nome antigo."""
    return box(True, spacing, style)


def classes(widget, *nomes):
    contexto = widget.get_style_context()
    for antiga in ('bom', 'aviso', 'perigo', 'info', 'ok', 'erro', 'espera', 'feita', 'agora', 'depois'):
        contexto.remove_class(antiga)
    for nome in nomes:
        contexto.add_class(nome)


def date(value):
    if not value:
        return 'Ainda não realizada'
    try:
        return datetime.fromisoformat(value).astimezone().strftime('%d/%m/%Y às %H:%M')
    except ValueError:
        return 'Data indisponível'


def logo(tamanho):
    try:
        return Gtk.Image.new_from_pixbuf(GdkPixbuf.Pixbuf.new_from_file_at_scale(ICONE, tamanho, tamanho, True))
    except GLib.Error:
        return Gtk.Image.new_from_icon_name('nexus-agente', Gtk.IconSize.DND)


class Window(Gtk.Window):
    def __init__(self):
        super().__init__(title='Agente Nexus')
        self.get_style_context().add_class('nexus')
        self.set_default_size(820, -1)
        self.set_resizable(False)
        self.set_position(Gtk.WindowPosition.CENTER)
        self.set_icon_name('nexus-agente')
        self.connect('destroy', self.close)
        self.closed = False
        self.refreshing = False
        self.operation = False
        self.configured = None
        self.server = ''

        raiz = box(True, 16, 'fundo corpo')
        self.add(raiz)

        # ---------------------------------------------------------- topo
        topo = box(False, 10)
        marca = box(False, 10, 'pilula')
        marca.pack_start(logo(26), False, False, 0)
        marca.pack_start(label('AGENTE NEXUS', 'marca', wrap=False), False, False, 0)
        topo.pack_start(marca, False, False, 0)
        estado = box(False, 9, 'pilula')
        self.ponto = Gtk.Box()
        self.ponto.get_style_context().add_class('ponto')
        self.ponto.set_valign(Gtk.Align.CENTER)
        estado.pack_start(self.ponto, False, False, 6)
        self.servico = label('Serviço systemd · consultando…', 'mudo', wrap=False)
        estado.pack_start(self.servico, False, False, 0)
        topo.pack_end(estado, False, False, 0)
        raiz.pack_start(topo, False, False, 0)

        # ---------------------------------------------------------- situação
        heroi = box(False, 20, 'vidro')
        self.selo = Gtk.Label(label='…')
        self.selo.get_style_context().add_class('selo')
        self.selo.set_valign(Gtk.Align.START)
        heroi.pack_start(self.selo, False, False, 0)
        textos = box(True, 4)
        textos.pack_start(label('SITUAÇÃO', 'sobrelinha'), False, False, 0)
        self.title = label('Conectando ao serviço…', 'manchete')
        textos.pack_start(self.title, False, False, 0)
        self.stage = label('Consultando o agente que roda neste computador.', 'texto')
        textos.pack_start(self.stage, False, False, 0)
        self.aviso_sync = Gtk.Revealer()
        textos.pack_start(self.aviso_sync, False, False, 6)
        heroi.pack_start(textos, True, True, 0)
        self.sync = Gtk.Button(label='⟳  Sincronizar agora')
        self.sync.get_style_context().add_class('primario')
        self.sync.set_valign(Gtk.Align.CENTER)
        self.sync.set_sensitive(False)
        self.sync.connect('clicked', self.synchronize)
        heroi.pack_end(self.sync, False, False, 0)
        raiz.pack_start(heroi, False, False, 0)

        # ---------------------------------------------------------- fila de aprovação
        # Visível enquanto a TI não aprovou a máquina no Nexus. O código de
        # conferência é o mesmo que a TI vê ao lado da máquina na fila.
        self.fila = box(False, 22, 'vidro')
        esquerda = box(True, 4)
        esquerda.pack_start(label('CÓDIGO DE CONFERÊNCIA', 'sobrelinha'), False, False, 0)
        self.conferencia = label('—', 'conferencia', wrap=False, selectable=True)
        esquerda.pack_start(self.conferencia, False, False, 0)
        self.fila_texto = label('', 'texto')
        self.fila_texto.set_max_width_chars(52)
        esquerda.pack_start(self.fila_texto, False, False, 2)
        self.etapas = box(False, 8)
        self.etapas.set_margin_top(10)
        self.pilulas = [label(nome, 'etapa depois', wrap=False) for nome in ('✓ Inscrita', '◷ Aprovação da TI', '● Coleta')]
        for pilula in self.pilulas:
            self.etapas.pack_start(pilula, False, False, 0)
        esquerda.pack_start(self.etapas, False, False, 0)
        self.fila.pack_start(esquerda, True, True, 0)
        direita = box(True, 4)
        direita.set_valign(Gtk.Align.CENTER)
        direita.pack_start(label('PROTEÇÃO DA CHAVE', 'sobrelinha', wrap=False), False, False, 0)
        self.fila_protecao = label('—', 'valor', wrap=False)
        direita.pack_start(self.fila_protecao, False, False, 0)
        self.fila.pack_end(direita, False, False, 0)
        self.fila.set_no_show_all(True)
        raiz.pack_start(self.fila, False, False, 0)

        # ---------------------------------------------------------- dados
        grade = Gtk.Grid(column_spacing=16, row_spacing=16, column_homogeneous=True)
        self.values = {}
        cartoes = [
            ('▣', 'COMPUTADOR', 'hostname', 'version'),
            ('◎', 'SERVIDOR NEXUS', 'server', 'service'),
            ('◆', 'ATIVO VINCULADO', 'asset', 'software'),
            ('↑', 'ÚLTIMO ENVIO CONFIRMADO', 'success', 'attempt'),
        ]
        for indice, (glifo, titulo, principal, secundario) in enumerate(cartoes):
            cartao = box(True, 4, 'vidro')
            cabeca = box(False, 8)
            cabeca.pack_start(label(glifo, 'glifo', wrap=False), False, False, 0)
            cabeca.pack_start(label(titulo, 'sobrelinha', wrap=False), False, False, 0)
            cartao.pack_start(cabeca, False, False, 2)
            valor = label('—', 'valor', selectable=True)
            valor.set_max_width_chars(30)
            cartao.pack_start(valor, False, False, 0)
            extra = label('', 'mudo', selectable=True)
            cartao.pack_start(extra, False, False, 0)
            self.values[principal], self.values[secundario] = valor, extra
            grade.attach(cartao, indice % 2, indice // 2, 1, 1)
        raiz.pack_start(grade, False, False, 0)

        # ---------------------------------------------------------- conexão
        conexao = box(True, 0, 'vidro')
        cabeca = box(False, 8)
        cabeca.pack_start(label('⚙', 'glifo', wrap=False), False, False, 0)
        cabeca.pack_start(label('CONEXÃO COM O NEXUS', 'sobrelinha', wrap=False), False, False, 0)
        self.alternar = Gtk.Button(label='Mostrar')
        self.alternar.get_style_context().add_class('fantasma')
        self.alternar.connect('clicked', lambda *_: self.mostrar_conexao(not self.revelar.get_reveal_child()))
        cabeca.pack_end(self.alternar, False, False, 0)
        conexao.pack_start(cabeca, False, False, 0)
        self.revelar = Gtk.Revealer(transition_type=Gtk.RevealerTransitionType.SLIDE_DOWN, transition_duration=180)
        campos = box(True, 10)
        campos.set_margin_top(12)
        linha = Gtk.Grid(column_spacing=12, row_spacing=6)
        self.campo_servidor = Gtk.Entry(placeholder_text='https://nexus.empresa.com.br', hexpand=True)
        self.campo_codigo = Gtk.Entry(placeholder_text='XXXX-XXXX-XXXX', width_chars=18)
        self.campo_codigo.connect('changed', self.maiusculas)
        self.campo_servidor.connect('activate', self.configurar)
        self.campo_codigo.connect('activate', self.configurar)
        linha.attach(label('Endereço do Nexus', 'mudo', wrap=False), 0, 0, 1, 1)
        linha.attach(label('Código de instalação (opcional)', 'mudo', wrap=False), 1, 0, 1, 1)
        linha.attach(self.campo_servidor, 0, 1, 1, 1)
        linha.attach(self.campo_codigo, 1, 1, 1, 1)
        campos.pack_start(linha, False, False, 0)
        rodape = box(False, 12)
        rodape.pack_start(label('Sem código, a máquina entra na fila de aprovação da TI no Nexus. '
                                'Gravar a conexão pede a senha de administrador.', 'mudo'), True, True, 0)
        self.configure = Gtk.Button(label='Conectar')
        self.configure.get_style_context().add_class('primario')
        self.configure.set_valign(Gtk.Align.CENTER)
        self.configure.connect('clicked', self.configurar)
        rodape.pack_end(self.configure, False, False, 0)
        campos.pack_start(rodape, False, False, 0)
        self.aviso_conexao = Gtk.Revealer()
        campos.pack_start(self.aviso_conexao, False, False, 0)
        self.revelar.add(campos)
        conexao.pack_start(self.revelar, False, False, 0)
        raiz.pack_start(conexao, False, False, 0)

        # ---------------------------------------------------------- diagnóstico
        diagnostico = box(True, 6, 'vidro')
        cabeca = box(False, 8)
        cabeca.pack_start(label('✚', 'glifo', wrap=False), False, False, 0)
        cabeca.pack_start(label('DIAGNÓSTICO', 'sobrelinha', wrap=False), False, False, 0)
        diagnostico.pack_start(cabeca, False, False, 0)
        self.diagnostic = label('Os resultados são atualizados automaticamente.', 'texto', selectable=True)
        diagnostico.pack_start(self.diagnostic, False, False, 0)
        raiz.pack_start(diagnostico, False, False, 0)

        # ---------------------------------------------------------- rodapé
        fim = box(False, 8)
        fim.pack_start(label('O serviço continua coletando depois que esta janela fecha.', 'rodape', wrap=False), False, False, 0)
        self.versao = label('Versão ' + VERSION, 'rodape claro', wrap=False)
        fim.pack_end(self.versao, False, False, 0)
        raiz.pack_start(fim, False, False, 0)

        self.timer = GLib.timeout_add_seconds(3, self.refresh)
        self.refresh()

    # ------------------------------------------------------------------ apoio

    def close(self, *_):
        self.closed = True
        GLib.source_remove(self.timer)
        Gtk.main_quit()

    def async_task(self, task, done):
        def work():
            try:
                result, error = task(), None
            except Exception as exc:
                result, error = None, str(exc)
            GLib.idle_add(lambda: None if self.closed else done(result, error))
        threading.Thread(target=work, daemon=True).start()

    def maiusculas(self, entrada):
        texto = entrada.get_text()
        if texto != texto.upper():
            posicao = entrada.get_position()
            entrada.set_text(texto.upper())
            entrada.set_position(posicao)

    def nota(self, revealer, texto, tipo='info'):
        filho = revealer.get_child()
        if filho:
            revealer.remove(filho)
        if texto:
            item = label(texto, 'nota ' + tipo)
            revealer.add(item)
            item.show()
        revealer.set_reveal_child(bool(texto))

    def pintar_fila(self, data):
        estado = data.get('estado')
        if estado not in ('pendente', 'recusado', 'suspenso', 'revogado'):
            self.fila.hide()
            return
        self.conferencia.set_text(data.get('conferencia') or '—')
        self.fila_protecao.set_text(data.get('protecao') or '—')
        if estado == 'pendente':
            texto, atual, erro = ('Se a TI pedir, informe este código: ele aparece ao lado desta máquina na fila '
                                  'de aprovação do Nexus e confirma que é esta máquina.'), 1, False
        elif estado == 'suspenso':
            texto, atual, erro = 'O vínculo está suspenso. A coleta volta sozinha quando a TI reativar a máquina.', 2, True
        elif estado == 'recusado':
            texto, atual, erro = 'A TI recusou esta máquina. Depois de corrigir, use "Conectar" de novo para voltar à fila.', 1, True
        else:
            texto, atual, erro = 'Esta máquina não pode mais enviar dados ao Nexus. Fale com a TI.', 1, True
        self.fila_texto.set_text(texto)
        for indice, pilula in enumerate(self.pilulas):
            classes(pilula, 'feita' if indice < atual else ('erro' if erro else 'agora') if indice == atual else 'depois')
        self.fila.show_all()

    def mostrar_conexao(self, aberta):
        self.revelar.set_reveal_child(aberta)
        self.alternar.set_label('Ocultar' if aberta else 'Mostrar')

    # ------------------------------------------------------------------ estado

    def refresh(self):
        if not self.refreshing:
            self.refreshing = True
            self.async_task(lambda: call({'operacao': 'status'}), self.paint)
        return True

    def paint(self, data, error):
        self.refreshing = False
        self.configure.set_sensitive(not self.operation)
        if error:
            classes(self.selo, 'perigo')
            self.selo.set_text('✕')
            classes(self.ponto, 'perigo')
            self.servico.set_text('Serviço systemd · sem comunicação')
            self.title.set_text('Serviço indisponível')
            self.stage.set_text('A janela não conseguiu falar com o serviço nexus-agente.')
            self.diagnostic.set_text('No terminal: systemctl status nexus-agente')
            self.sync.set_sensitive(False)
            return
        configurado = bool(data.get('configurado'))
        self.server = data.get('servidor', '')
        if self.configured is None:
            self.campo_servidor.set_text(self.server)
            self.mostrar_conexao(not configurado)
        self.configured = configurado
        self.configure.set_label('Trocar vínculo' if configurado else 'Conectar')

        estado = data.get('estado')
        self.pintar_fila(data)
        if data.get('ocupado'):
            tom, glifo, titulo = 'bom', '⟳', 'Sincronizando…'
        elif estado == 'pendente':
            tom, glifo, titulo = 'espera', '◷', 'Aguardando aprovação'
        elif estado == 'recusado':
            tom, glifo, titulo = 'perigo', '✕', 'Recusada pela TI'
        elif estado == 'suspenso':
            tom, glifo, titulo = 'aviso', '!', 'Vínculo suspenso'
        elif estado == 'revogado':
            tom, glifo, titulo = 'perigo', '✕', 'Vínculo revogado'
        elif not configurado:
            tom, glifo, titulo = 'aviso', '!', 'Conexão não configurada'
        elif data.get('erro'):
            tom, glifo, titulo = 'perigo', '!', 'Atenção à comunicação'
        elif data.get('sucesso_em'):
            tom, glifo, titulo = 'bom', '✓', 'Inventário em dia'
        else:
            tom, glifo, titulo = 'bom', '✓', 'Pronto para sincronizar'
        classes(self.selo, tom)
        self.selo.set_text(glifo)
        classes(self.ponto, 'perigo' if data.get('erro') else 'bom')
        self.servico.set_text('Serviço systemd · ' + data.get('servico', 'Em execução'))
        self.title.set_text(titulo)
        if estado in ('pendente', 'recusado', 'suspenso', 'revogado') and data.get('mensagem'):
            self.stage.set_text(data['mensagem'])
        else:
            self.stage.set_text(data.get('etapa') or 'Informe o endereço do Nexus para começar.')

        self.values['hostname'].set_text(data.get('hostname', '—'))
        self.values['version'].set_text('Agente ' + data.get('versao', VERSION))
        self.values['server'].set_text(self.server or 'Não configurado')
        self.values['service'].set_text('Conectado' if configurado else 'Aguardando conexão')
        self.values['asset'].set_text('#' + str(data['ativo_id']) if data.get('ativo_id')
                                      else 'Aguardando aprovação' if estado == 'pendente' else 'Aguardando vínculo')
        self.values['software'].set_text(f"{data['pacotes']} pacotes instalados" if data.get('pacotes') else 'Softwares: aguardando coleta')
        self.values['success'].set_text(date(data.get('sucesso_em')))
        self.values['attempt'].set_text('Última tentativa: ' + date(data.get('tentativa_em')))
        self.versao.set_text('Versão ' + data.get('versao', VERSION))
        self.diagnostic.set_text(data.get('erro') or data.get('aviso') or 'Nenhuma falha no último ciclo.')
        self.sync.set_label('⟳  Verificar agora' if estado in ('pendente', 'suspenso') else '⟳  Sincronizar agora')
        self.sync.set_sensitive(configurado and not data.get('ocupado') and not self.operation)

    # ------------------------------------------------------------------ ações

    def synchronize(self, *_):
        self.sync.set_sensitive(False)
        self.operation = True
        self.nota(self.aviso_sync, '')
        self.async_task(lambda: call({'operacao': 'sincronizar'}), self.sincronizado)

    def sincronizado(self, result, error):
        self.operation = False
        self.nota(self.aviso_sync, error or (result or {}).get('mensagem', 'Sincronização solicitada.'),
                  'erro' if error else 'ok')
        self.refresh()

    def configurar(self, *_):
        if self.operation:
            return
        servidor = self.campo_servidor.get_text().strip().rstrip('/')
        codigo = self.campo_codigo.get_text().strip()
        if not servidor.startswith(('http://', 'https://')):
            self.nota(self.aviso_conexao, 'Informe o endereço completo do Nexus, começando com https://.', 'erro')
            return
        if codigo and len(codigo) < 4:
            self.nota(self.aviso_conexao, 'Código de instalação inválido. Deixe em branco para enviar à fila de aprovação.', 'erro')
            return
        payload = {'operacao': 'configurar', 'servidor': servidor, 'codigo': codigo}
        self.operation = True
        self.configure.set_sensitive(False)
        self.sync.set_sensitive(False)
        self.nota(self.aviso_conexao, 'Aguardando a autorização de administrador e a resposta do Nexus…', 'info')

        def configure():
            result = subprocess.run(['pkexec', '/usr/lib/nexus-agente/nexus-configurar'],
                                    input=json.dumps(payload), text=True, capture_output=True, timeout=180)
            if result.returncode:
                raise RuntimeError(result.stdout.strip() or 'Configuração cancelada ou recusada.')
            return json.loads(result.stdout)
        self.async_task(configure, self.configurado)

    def configurado(self, result, error):
        self.operation = False
        if error:
            self.nota(self.aviso_conexao, error, 'erro')
        else:
            self.campo_codigo.set_text('')
            self.nota(self.aviso_conexao, (result or {}).get('mensagem', 'Conexão gravada. A primeira coleta começa em instantes.'), 'ok')
        self.refresh()


def main():
    css = Gtk.CssProvider()
    css.load_from_data(CSS)
    Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    win = Window()
    win.show_all()
    Gtk.main()


if __name__ == '__main__':
    main()
