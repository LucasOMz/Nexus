# Agente Nexus para Linux 1.0.0

Serviço systemd de inventário, com aplicativo GTK para acompanhar a conexão.
O pacote é destinado a Ubuntu 22.04 ou superior e Debian 12 ou superior, com
Python 3.10+, systemd e GTK 3. Funciona em x86-64 e ARM64 quando essas dependências
estão disponíveis. A validação local foi realizada no Ubuntu 26.04 via WSL2.

## Instalação

Baixe o pacote em `dist` e instale pelo terminal

```sh
sudo apt install ./nexus-agente_1.0.0_all.deb
```

Vindo das versões de teste 1.1 ou 1.2, acrescente `--allow-downgrades`. O vínculo é mantido.

O pacote instala as dependências disponíveis nos repositórios da distribuição,
cria e habilita o serviço `nexus-agente` e inicia a execução. O daemon sobe no
boot e continua funcionando sem usuário logado. O systemd reinicia o processo
caso ele falhe. O aplicativo fica no menu de aplicações como **Agente Nexus**.

Para conectar pelo terminal logo após instalar:

```sh
sudo /usr/lib/nexus-agente/nexus-configurar <<'JSON'
{"operacao":"configurar","servidor":"http://nexus.empresa.local:4545"}
JSON
```

Substitua `servidor` pelo endereço base do seu Nexus, sem `/#/home`. Sem código,
a máquina entra na **fila de aprovação** do Nexus e a coleta começa sozinha assim
que a TI aprovar. Para aprovar direto, acrescente `"codigo":"AAAA-BBBB-CCCC"` com
um código de instalação gerado em **Administração → Agente Nexus**. A regra que
aprova por código precisa estar ligada em **Configurações**, na mesma tela.
O `.deb` não recebe esses parâmetros pelo `apt`: o auxiliar configura o serviço
depois da instalação e dispara a primeira coleta. Na atualização de uma máquina
já vinculada, basta instalar o pacote; não repita a configuração.

Pela interface: abra **Agente Nexus** no menu de aplicativos. Tudo fica numa
tela só, no mesmo visual do agente Windows: situação, dados da coleta, conexão
e diagnóstico. Sem vínculo, a seção **Conexão com o Nexus** já abre pronta;
informe a URL (o código de instalação é opcional) e clique em **Conectar**.
Enquanto a TI não aprova, um cartão mostra **Aguardando aprovação** com o código
de conferência, o mesmo que aparece ao lado da máquina na fila do Nexus. O ambiente gráfico
solicitará uma autorização administrativa pelo PolicyKit. O código trafega pela
entrada padrão do auxiliar, mantendo a linha de comando livre da credencial.

Após configurar, o serviço faz a primeira coleta automaticamente. Clicar em
**Sincronizar agora** solicita uma nova coleta sem pedir senha administrativa.
A tela atualiza a situação a cada três segundos. Fechar a janela mantém o
serviço ativo. Não é necessário iniciar uma janela automaticamente no login.

![Primeiro acesso](docs/01-primeiro-acesso.png)

![Conectado](docs/02-conectado.png)

As capturas usam estados simulados do serviço.

Em um servidor sem interface gráfica, configure usando o auxiliar como root

```sh
sudo /usr/lib/nexus-agente/nexus-configurar
```

Informe uma linha JSON na entrada padrão e encerre com Ctrl+D

```json
{"operacao":"configurar","servidor":"https://nexus.empresa.com"}
```

Use HTTPS com a CA corporativa instalada no sistema operacional. O agente
valida certificados e recusa redirecionamento durante envio de credenciais.

## Coleta e ações

Inclui hostname, serial DMI ou identificador derivado do machine-id quando o
fabricante não fornece serial, CPU, memória, sistema, kernel, interfaces de
rede e pacotes instalados via dpkg ou rpm. As sessões locais são registradas
nos detalhes, sem atribuir automaticamente a custódia do ativo.

O serviço respeita o intervalo devolvido pelo Nexus, usa dispersão entre
máquinas e aumenta o intervalo de tentativa após falhas. Consulta ações remotas
a cada 30–40 segundos. Aceita somente as ações existentes de coletar, testar
comunicação e consultar o serviço. Resultados aguardando confirmação são
persistidos para tentar novamente após falha de rede ou reinício.

O protótipo Rust fica fora desta implementação. Este agente Linux usa dados
próprios em `/var/lib/nexus-agente`. A identidade da máquina é uma chave ECDSA
P-256 (`chave.pem`) criada na própria máquina, com permissão 0600 em diretório
0700, acessível só ao root; o Nexus guarda apenas a chave pública e entrega ao
serviço uma credencial de 1 hora a cada desafio assinado. Uma imagem clonada é
reconhecida pelo `/etc/machine-id` e pelo UUID da placa: a cópia cria uma chave
nova e se inscreve de novo. O pacote depende de `python3-cryptography`. O socket local oferece apenas status e solicitação
limitada de sincronização aos usuários locais; configurar exige UID 0 validado
pelo kernel. O serviço precisa de root para ler identificadores de hardware.

## Atualização, diagnóstico e remoção

Instale o novo `.deb` com o mesmo comando para atualizar. O vínculo e o estado
são preservados. O script do pacote reinicia o serviço ao fim da atualização.

```sh
systemctl status nexus-agente
journalctl -u nexus-agente -n 100 --no-pager
sudo systemctl restart nexus-agente
sudo apt remove nexus-agente   # mantém o vínculo para reinstalar
sudo apt purge nexus-agente    # apaga também a chave e o vínculo
```

`apt remove` preserva `/var/lib/nexus-agente`: ao reinstalar, a máquina volta
com o mesmo vínculo. `apt purge` apaga a pasta, e a próxima instalação se
inscreve como conexão nova (o Nexus a devolve ao ativo de mesmo serial, se
existir). Se o ativo for excluído no Nexus, o agente se inscreve de novo
sozinho, sem precisar reinstalar. A revogação da
máquina é feita no Nexus, em Administração → Agente Nexus → Máquinas. Esse pacote usa o padrão de assinatura de repositório
APT quando distribuído por um repositório corporativo; o `.deb` avulso entregue
aqui inclui hashes SHA-256 para conferência da integridade.

## Compilar e testar

```sh
python3 -m unittest discover -s tests -v
sh build-deb.sh
```

O serviço e o aplicativo não dependem de pacotes pip. O pacote é `Architecture:
all` por ser Python, mas cada distribuição precisa fornecer as dependências
GTK/PolicyKit do próprio ambiente. Outras distribuições exigem empacotamento
específico e teste local. Não há promessa de compatibilidade com todos os
desktops Linux a partir de um teste em WSL.
