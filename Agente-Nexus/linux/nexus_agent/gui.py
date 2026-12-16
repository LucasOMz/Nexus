"""Interface GTK para status e operação do serviço Linux."""
import json
import subprocess
import threading
from datetime import datetime

import gi
gi.require_version('Gtk', '3.0')
gi.require_version('Gdk', '3.0')
from gi.repository import Gdk, GLib, Gtk
from .client import call
from . import VERSION

CSS = b'''
window { background: #f3f6f4; color: #192c25; font-family: Sans; }
.header { background: #112a22; padding: 24px; }
.brand { color: #f6fffa; font-size: 26px; font-weight: bold; }
.subtitle { color: #a9cfb9; font-size: 13px; }
.content { padding: 24px; }
.card { background: white; border: 1px solid #d8e2dc; border-radius: 12px; padding: 20px; }
.title { font-size: 21px; font-weight: bold; }
.muted { color: #60756a; font-size: 12px; }
.value { font-size: 14px; font-weight: bold; }
.success { color: #087344; }
.warning { color: #9a5911; }
button { background: #ffffff; border: 1px solid #bacdc1; border-radius: 8px; padding: 10px 16px; box-shadow: none; }
button.primary { background: #087344; color: white; border-color: #087344; font-weight: bold; }
button:disabled { color: #8b9b91; border-color: #d8e2dc; background: #e8efeb; }
entry { min-height: 36px; border-radius: 7px; }
.footer { padding: 12px; color: #60756a; font-size: 11px; }
'''


def label(text='', style=None):
    item = Gtk.Label(label=text, xalign=0)
    item.set_line_wrap(True)
    if style:
        item.get_style_context().add_class(style)
    return item


def vertical(spacing=8, style=None):
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=spacing)
    if style:
        box.get_style_context().add_class(style)
    return box


def date(value):
    if not value:
        return 'Ainda não realizada'
    try:
        return datetime.fromisoformat(value).astimezone().strftime('%d/%m/%Y às %H:%M:%S')
    except ValueError:
        return 'Data indisponível'


class Window(Gtk.Window):
    def __init__(self):
        super().__init__(title='Agente Nexus')
        self.set_default_size(700, 680)
        self.set_position(Gtk.WindowPosition.CENTER)
        self.connect('destroy', self.close)
        self.closed = False
        self.refreshing = False
        self.operation = False
        self.server = ''
        self.set_icon_name('nexus-agente')
        root = vertical(0)
        self.add(root)
        header = vertical(5, 'header')
        header.pack_start(label('Nexus', 'brand'), False, False, 0)
        header.pack_start(label('Agente Linux · Inventário e conexão', 'subtitle'), False, False, 0)
        root.pack_start(header, False, False, 0)
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        root.pack_start(scroll, True, True, 0)
        body = vertical(18, 'content')
        scroll.add(body)
        card = vertical(8, 'card')
        self.title = label('Conectando ao serviço…', 'title')
        self.stage = label('Consultando o agente que roda neste computador.')
        card.pack_start(self.title, False, False, 0)
        card.pack_start(self.stage, False, False, 0)
        body.pack_start(card, False, False, 0)
        grid = Gtk.Grid(column_spacing=24, row_spacing=18)
        self.values = {}
        for index, (key, text) in enumerate([('hostname', 'COMPUTADOR'), ('service', 'SERVIÇO'),
                ('server', 'SERVIDOR NEXUS'), ('asset', 'ATIVO VINCULADO'),
                ('success', 'ÚLTIMO ENVIO CONFIRMADO'), ('attempt', 'ÚLTIMA TENTATIVA'),
                ('software', 'INVENTÁRIO DE SOFTWARE'), ('version', 'VERSÃO DO AGENTE')]):
            field = vertical(5)
            field.pack_start(label(text, 'muted'), False, False, 0)
            value = label('—', 'value')
            value.set_selectable(True)
            value.set_max_width_chars(36)
            field.pack_start(value, False, False, 0)
            self.values[key] = value
            grid.attach(field, index % 2, index // 2, 1, 1)
            field.set_hexpand(True)
        body.pack_start(grid, False, False, 0)
        self.diagnostic = label('Os resultados serão atualizados automaticamente.')
        diagnostic = vertical(8, 'card')
        diagnostic.pack_start(label('Diagnóstico', 'value'), False, False, 0)
        diagnostic.pack_start(self.diagnostic, False, False, 0)
        body.pack_start(diagnostic, False, False, 0)
        actions = Gtk.Box(spacing=10)
        self.configure = Gtk.Button(label='Configurar conexão')
        self.configure.connect('clicked', self.configure_dialog)
        self.sync = Gtk.Button(label='Sincronizar agora')
        self.sync.set_sensitive(False)
        self.sync.get_style_context().add_class('primary')
        self.sync.connect('clicked', self.synchronize)
        actions.pack_start(self.configure, True, True, 0)
        actions.pack_start(self.sync, True, True, 0)
        body.pack_start(actions, False, False, 0)
        root.pack_start(label('O serviço continua funcionando após fechar esta janela.', 'footer'), False, False, 0)
        self.timer = GLib.timeout_add_seconds(3, self.refresh)
        self.refresh()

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

    def refresh(self):
        if not self.refreshing:
            self.refreshing = True
            self.async_task(lambda: call({'operacao': 'status'}), self.paint)
        return True

    def paint(self, data, error):
        self.refreshing = False
        self.configure.set_sensitive(not self.operation)
        if error:
            self.title.set_text('Serviço indisponível')
            self.stage.set_text('Verifique a instalação e o serviço nexus-agente.')
            self.diagnostic.set_text('Abra o terminal e execute: systemctl status nexus-agente')
            self.values['service'].set_text('Sem comunicação local')
            self.sync.set_sensitive(False)
            return
        self.server = data.get('servidor', '')
        self.title.set_text('Sincronizando…' if data.get('ocupado') else
                            'Conexão não configurada' if not data.get('configurado') else
                            'Atenção à comunicação' if data.get('erro') else
                            'Inventário atualizado' if data.get('sucesso_em') else 'Pronto para sincronizar')
        self.stage.set_text(data.get('etapa') or 'Configure o servidor e o código de instalação para iniciar.')
        self.values['hostname'].set_text(data.get('hostname', '—'))
        self.values['service'].set_text(data.get('servico', 'Em execução'))
        self.values['server'].set_text(self.server or 'Não configurado')
        self.values['asset'].set_text('#' + str(data['ativo_id']) if data.get('ativo_id') else 'Aguardando vínculo')
        self.values['success'].set_text(date(data.get('sucesso_em')))
        self.values['attempt'].set_text(date(data.get('tentativa_em')))
        self.values['software'].set_text(f"{data['pacotes']} pacotes" if 'pacotes' in data else 'Aguardando coleta')
        self.values['version'].set_text(data.get('versao', VERSION))
        self.diagnostic.set_text(data.get('erro') or data.get('aviso') or 'Nenhuma falha registrada no último ciclo.')
        self.sync.set_sensitive(bool(data.get('configurado')) and not data.get('ocupado') and not self.operation)

    def synchronize(self, *_):
        self.sync.set_sensitive(False)
        self.operation = True
        self.async_task(lambda: call({'operacao': 'sincronizar'}), self.completed)

    def completed(self, result, error):
        self.operation = False
        self.refresh()
        message = error or (result or {}).get('mensagem', 'Solicitação concluída.')
        dialog = Gtk.MessageDialog(transient_for=self, modal=True, message_type=Gtk.MessageType.INFO,
                                   buttons=Gtk.ButtonsType.OK, text=message)
        dialog.run()
        dialog.destroy()

    def configure_dialog(self, *_):
        dialog = Gtk.Dialog(title='Configurar conexão', transient_for=self, modal=True)
        dialog.add_buttons('Cancelar', Gtk.ResponseType.CANCEL, 'Conectar', Gtk.ResponseType.OK)
        box = dialog.get_content_area()
        box.set_border_width(24)
        box.set_spacing(10)
        box.pack_start(label('A configuração exige autorização administrativa.\nO serviço iniciará a coleta após confirmar o vínculo.'), False, False, 0)
        server = Gtk.Entry(text=self.server)
        server.set_placeholder_text('https://nexus.empresa.com')
        code = Gtk.Entry()
        code.set_visibility(False)
        for title, field in [('Servidor Nexus', server), ('Código de instalação', code)]:
            box.pack_start(label(title, 'value'), False, False, 0)
            box.pack_start(field, False, False, 0)
        dialog.show_all()
        if dialog.run() == Gtk.ResponseType.OK:
            payload = {'operacao': 'configurar', 'servidor': server.get_text(), 'codigo': code.get_text()}
            self.operation = True
            self.configure.set_sensitive(False)
            self.sync.set_sensitive(False)

            def configure():
                result = subprocess.run(['pkexec', '/usr/lib/nexus-agente/nexus-configurar'],
                                        input=json.dumps(payload), text=True, capture_output=True, timeout=180)
                if result.returncode:
                    raise RuntimeError(result.stdout.strip() or 'Configuração cancelada ou recusada.')
                return json.loads(result.stdout)
            self.async_task(configure, self.completed)
        code.set_text('')
        dialog.destroy()


def main():
    css = Gtk.CssProvider()
    css.load_from_data(CSS)
    Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    win = Window()
    win.show_all()
    Gtk.main()


if __name__ == '__main__':
    main()
