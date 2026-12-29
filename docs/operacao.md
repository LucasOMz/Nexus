# Operação

Guia de quem cuida do servidor: implantação, HTTPS, backup, impressão e solução
de problemas. Para a primeira instalação, comece pelo [README](../README.md#instalar).

- [Implantar no Portainer](#implantar-no-portainer)
- [HTTPS com o Nginx Proxy Manager](#https-com-o-nginx-proxy-manager)
- [Preparar os volumes da API](#preparar-os-volumes-da-api)
- [Atualizando de uma versão anterior](#atualizando-de-uma-versão-anterior)
- [Backup](#backup)
- [Impressão de etiquetas](#impressão-de-etiquetas)
- [QR Code](#qr-code)
- [Login pelo Active Directory](#login-pelo-active-directory)
- [Monitor de impressoras](#monitor-de-impressoras)
- [Segurança](#segurança)
- [Problemas comuns](#problemas-comuns)
- [Apagar tudo em ambiente de teste](#apagar-tudo-em-ambiente-de-teste)
- [Para desenvolvedores](#para-desenvolvedores)

## Implantar no Portainer

Em **Stacks → Add stack → Repository**, informe o repositório e use
`docker-compose.yml` em **Compose path**. Colar o arquivo no **Web editor** não
funciona, porque a imagem é montada a partir do código.

O servidor precisa ser **Linux com Docker**. Em Windows Server, use uma máquina
virtual Linux.

| Serviço | Para que serve |
| --- | --- |
| `api` | O Nexus: telas e API, na porta 4545 |
| `db` | Banco PostgreSQL 15 |
| `redis` | Conta os acessos, para limitar tentativas em excesso |
| `monitor-impressoras` | Lê as impressoras pela rede |
| `ajustar-volumes` | Corrige permissões e encerra. O status **Exited (0)** é normal |

| Onde os dados ficam | O que tem |
| --- | --- |
| Volume `pgdata` | O banco |
| Volume `media` | Fotos, termos e anexos |
| Volume `segredos` | As chaves do sistema |
| Pasta `NEXUS_BACKUP_DIR` do servidor | Os backups |

**DNS interno.** A stack usa o DNS do servidor. Se ela não encontrar o Active
Directory ou as impressoras pelo nome, adicione `docker-compose.dns.yml` em
**Additional paths** e informe `NEXUS_DNS_1` e `NEXUS_DNS_2` com os IPs dos DNS da
empresa.

Para conferir se está no ar, abra `http://IP-DO-SERVIDOR:4545/health`.

## HTTPS com o Nginx Proxy Manager

O certificado fica no Nginx Proxy Manager, que encaminha para o Nexus por HTTP
na porta 4545. O endereço `https://IP:4545` não funciona.

1. No Proxy Host, informe o nome do Nexus, **Scheme** `http`, o IP do servidor e
   a porta `4545`. Escolha o certificado e ligue **Force SSL**.
2. Abra o Nexus pelo endereço novo e veja qual IP aparece no log da API:

   ```bash
   docker compose logs --tail 20 api
   ```

3. Se for o IP do proxy, e não o do seu computador, coloque-o em
   `FORWARDED_ALLOW_IPS` nas variáveis da stack e atualize. Para uma rede do
   Docker, use a faixa dela, como `172.20.0.0/16`.
4. Repita o passo 2: agora deve aparecer o IP do seu computador.

Sem essa variável, todas as pessoas aparecem com o IP do proxy na auditoria e
dividem o limite de acessos do endereço. **Nunca use `*`**: qualquer um poderia
falsificar o próprio IP.

O HSTS não é enviado pelo Nexus. Se quiser usá-lo, ligue **HSTS Enabled** no
Proxy Host depois que todos os acessos já estiverem em HTTPS.

## Preparar os volumes da API

A API roda com o usuário `10001`. Antes da primeira instalação, crie a pasta de
backups com esse dono:

```bash
sudo install -d -o 10001 -g 10001 -m 0750 /srv/nexus/backups
```

Os volumes `media` e `segredos` são ajustados sozinhos a cada subida.

Se a pasta de backups já existia com outro dono, confirme que ela é só do Nexus e
corrija:

```bash
sudo chown -hR 10001:10001 /srv/nexus/backups
```

Se outro programa copia essa pasta, como o Kopia, mantenha o acesso de leitura
dele. Sem permissão de escrita, o Nexus sobe, mas não cria backups e bloqueia as
operações que exigem um, como a exclusão em lote. O aviso aparece em
**Administração → Backups**.

## Atualizando de uma versão anterior

**Atualizar não apaga dados.** Nunca use `docker compose down -v` aqui.

1. Faça um backup em **Administração → Backups**.
2. Confira se você tem uma cópia do volume `segredos` fora do servidor.
3. No Portainer, abra a stack e use **Pull and redeploy**. Sem o Portainer, na
   pasta do projeto:

   ```bash
   docker compose up -d --build --remove-orphans
   ```

Na subida, o Nexus cria as tabelas e as colunas que faltarem.

**Vindo de uma versão anterior à 1.0**, confira antes:

- **`POSTGRES_PASSWORD` agora é obrigatória.** Se você nunca a definiu, o banco foi
  criado com a senha `estoque`. Informe esse valor para subir e depois troque pela
  [seção 5 do guia do banco](banco.md).
- **Os DNS internos saíram do `docker-compose.yml`.** Se o login pelo AD ou as
  impressoras pararem de responder pelo nome, veja *DNS interno*, em
  [Implantar no Portainer](#implantar-no-portainer).
- **O serviço `nginx` antigo não existe mais.** Se ele ainda estiver na stack
  usando a porta 4545, remova-o.
- **Todos precisam entrar de novo** uma vez.

## Backup

O Nexus faz backup sozinho, **a cada 8 horas a partir das 02:00**. Os horários e o
tempo de guarda são mudados em **Administração → Backups**.

| O que entra | Como |
| --- | --- |
| Banco | Completo, todas as vezes |
| Fotos, termos e anexos | Completo a cada 30 dias e só o que mudou nos outros |
| Chaves do sistema | **Não entram.** Copie o volume `segredos` à parte |

Por padrão, ficam guardados todos os backups dos últimos 7 dias, um por dia até 30
dias e um por semana até 90 dias. O Nexus também faz um backup antes de importar,
excluir em lote ou restaurar.

> ⚠️ Os backups ficam **no mesmo servidor**. Copie a pasta `NEXUS_BACKUP_DIR` para
> outro lugar. Para usar uma pasta de rede, monte-a no servidor e aponte a
> variável para ela.

### Conferir se o backup funciona

```bash
docker compose exec api python scripts/verificar_backup.py
```

O script cria um backup, restaura em um banco temporário, compara e apaga só o que
ele criou. Os dados em uso não são tocados. Pelo Portainer, abra o console do
contêiner da API e rode `python scripts/verificar_backup.py`.

### Restaurar

1. Em **Administração → Backups**, escolha o arquivo e clique em **Restaurar**.
2. O Nexus testa o arquivo em um banco temporário e mostra o que tem nele.
3. Escolha se as fotos, os termos e os anexos também voltam.
4. Digite sua senha e a palavra `RESTAURAR`.

Antes de trocar, o Nexus faz um backup do estado atual. Depois, todos precisam
entrar de novo.

### Exportar e importar em CSV

Na mesma tela, a exportação gera um `.zip` com um CSV por tabela. A importação
mostra primeiro uma **simulação** do que será criado, atualizado ou ignorado. Use
o CSV para corrigir dados do dia a dia e o backup para recuperar o sistema.

## Impressão de etiquetas

Cadastre a impressora em **Administração → Impressão**. Para testar, abra um modelo
em **Administração → Etiquetas** e use **Imprimir teste**.

| Tipo | Funciona no Docker? |
| --- | --- |
| **Agente no Raspberry Pi** | Sim |
| **PDF** | Sim. Baixe e imprima em qualquer impressora |
| **Windows: fila compartilhada** | Sim. Só etiquetas ZPL e TSPL |
| **Fila local do CUPS** | **Não na imagem padrão:** falta o programa `lp` |

O CUPS local só funciona com o Nexus fora do Docker ou em uma imagem própria que
inclua esse programa.

### Impressora compartilhada no Windows

Serve para a impressora de etiquetas ligada a um computador ou servidor Windows.

1. No Windows, abra as **Propriedades da impressora → Compartilhamento**, marque
   **Compartilhar esta impressora** e use um nome curto, sem espaços. Exemplo: `SATO`.
2. Crie ou escolha uma conta só para isso, com senha e com a permissão **Imprimir**
   na aba **Segurança**. Não use uma conta de administrador.
3. No firewall do Windows, libere a porta **TCP 445** só para o servidor do Nexus.
4. Nas variáveis da stack do Nexus, informe a conta e atualize a stack:

   ```dotenv
   PRINT_SMB_USUARIO=EMPRESA\nexus.impressao
   PRINT_SMB_SENHA=SENHA-DA-CONTA
   ```

   Para uma conta criada no próprio computador, use `COMPUTADOR\usuario`. A mesma
   conta vale para todas as impressoras compartilhadas.

5. Em **Administração → Impressão**, cadastre com **Windows — fila compartilhada**,
   o endereço `\\computador\SATO` e o formato da impressora (ZPL ou TSPL).
6. Em **Administração → Etiquetas**, use **Imprimir teste**.

| Mensagem | O que fazer |
| --- | --- |
| Usuário ou senha recusados | Confira as duas variáveis e atualize a stack |
| A conta não tem permissão | Dê a permissão **Imprimir** à conta, na impressora |
| Não tem uma impressora com esse nome | Use o nome do **compartilhamento**, não o da impressora |
| O nome do computador não foi encontrado | Use o IP: `\\10.0.0.20\SATO` |
| Enviou, mas nada sai ou sai texto solto | Confira se o formato (ZPL ou TSPL) é o que a impressora entende |

### Agente no Raspberry Pi

O agente recebe a etiqueta do Nexus e entrega à impressora. Serve qualquer Linux
com CUPS, não só o Raspberry.

1. Instale as dependências em `/opt/nexus` e gere um token:

   ```bash
   sudo python3 -m venv /opt/nexus/venv
   sudo /opt/nexus/venv/bin/pip install fastapi uvicorn pydantic
   python3 -c "import secrets; print(secrets.token_urlsafe(32))"
   ```

2. Copie `scripts/raspberry_print_agent.py` para `/opt/nexus/` e crie o arquivo
   `/etc/nexus-print-agent.env`, com acesso só do administrador:

   ```dotenv
   RPI_PRINT_TOKEN=TOKEN-GERADO
   RPI_PRINT_QUEUES=zebra
   RPI_PRINT_RAW_DESTINATIONS=
   RPI_PRINT_HOST=0.0.0.0
   RPI_PRINT_TLS_CERT=/etc/nexus/agente.crt
   RPI_PRINT_TLS_KEY=/etc/nexus/agente.key
   ```

   | Variável | O que é |
   | --- | --- |
   | `RPI_PRINT_QUEUES` | Filas do CUPS liberadas |
   | `RPI_PRINT_RAW_DESTINATIONS` | Impressoras de rede liberadas, por IP ou nome. Só ZPL e TSPL |

3. Crie o serviço `/etc/systemd/system/raspberry-print.service`:

   ```ini
   [Unit]
   Description=Agente de impressão do Nexus
   After=network.target

   [Service]
   EnvironmentFile=/etc/nexus-print-agent.env
   ExecStart=/opt/nexus/venv/bin/python /opt/nexus/raspberry_print_agent.py
   Restart=always
   User=pi

   [Install]
   WantedBy=multi-user.target
   ```

4. Ative:

   ```bash
   sudo systemctl enable --now raspberry-print.service
   ```

5. Nas variáveis da stack do Nexus, informe o endereço e o mesmo token:

   ```dotenv
   PRINT_AGENT_URL=https://impressao.exemplo.com:9100
   PRINT_AGENT_TOKENS={"https://impressao.exemplo.com:9100":"TOKEN-GERADO"}
   ```

Para vários agentes, inclua um endereço e um token para cada um. O certificado
precisa ser confiável para o Nexus. No firewall, libere a porta 9100 só para o
servidor do Nexus.

### Modelos de etiqueta

Em **Administração → Etiquetas** você define o tamanho, os campos e o QR, com
prévia na tela. O **DPI** é o ajuste que mais causa etiqueta no tamanho errado:
confira se a impressora é de 203, 300 ou 600 dpi.

### Etiquetas em branco

Em **Leitura → Etiquetas em branco** você imprime QR Codes ainda sem dono:

1. Informe a quantidade e gere o lote.
2. Imprima e cole no equipamento.
3. Leia o código: o cadastro abre já ligado àquela etiqueta.

Cada etiqueta vale para um equipamento só. O código impresso também pode ser
digitado.

## QR Code

As etiquetas são assinadas com uma chave guardada no volume `segredos`. Sem ela,
os QR já impressos deixam de ser aceitos.

| Variável | Para que serve |
| --- | --- |
| `QR_EXIGIR_ASSINATURA` | `true` exige assinatura válida. `false` aceita a etiqueta mesmo com assinatura diferente |
| `QR_HMAC_SECRETS_ANTERIORES` | Chaves antigas ainda aceitas, separadas por vírgula. Permite trocar a chave sem reimprimir |

A leitura funciona com leitor USB, câmera do celular ou digitação. A câmera exige
HTTPS e um navegador compatível, como o Chrome no Android.

## Login pelo Active Directory

Configure em **Administração → Autenticação (AD)**:

1. Informe o **nome** do controlador de domínio, e não o IP, e a porta `636`. O
   nome precisa constar no certificado do servidor.
2. Informe a Base DN, a conta de leitura e o filtro, como
   `(sAMAccountName={usuario})`.
3. Use **Testar conexão** e **Testar login de um usuário**.

**Certificado interno da empresa:** coloque o arquivo PEM na pasta
`NEXUS_LDAP_CA_DIR` do servidor e aponte `LDAP_CA_FILE` para ele dentro do
contêiner, como `/etc/nexus/ldap-ca/empresa.pem`.

O AD só confere a senha. Quem pode entrar é definido no cadastro de usuários do
Nexus. O administrador local continua entrando com a senha do Nexus.

> Se a chave `JWT_SECRET` mudar, digite de novo a senha da conta de leitura nessa
> tela.

## Monitor de impressoras

O serviço `monitor-impressoras` lê toner, peças e contador por SNMP. Ele precisa
alcançar as impressoras pela rede, na porta **UDP 161**.

A coleta automática **começa desligada**. No **Monitor de impressoras**, abra a
configuração, ligue uma planta para testar e depois as outras. **Coletar agora**
lê na hora.

A previsão de troca usa a queda do nível nos últimos dias. Ela só aparece depois
de pelo menos três dias de coleta e recomeça quando o toner é trocado.

## Segurança

| Proteção | Como funciona |
| --- | --- |
| **Senhas** | Guardadas com bcrypt |
| **Verificação em duas etapas** | Com aplicativo autenticador e códigos de recuperação |
| **Permissões** | Por inventário, módulo, planta e ação. O servidor confere tudo, não só a tela |
| **Sessão** | Encerra por inatividade. O tempo fica em **Administração → Sessão e inatividade** |
| **Auditoria** | Cada registro é ligado ao anterior. **Conferir integridade** mostra se algo foi alterado |

### Limite de acessos

| O que | Limite por minuto |
| --- | ---: |
| Login na mesma conta | 10 |
| Login no mesmo endereço | 60 |
| Leitura de QR por usuário | 120 |
| Uso geral por usuário | 600 |

Ao passar do limite, a pessoa espera até um minuto.

### Limite de arquivos

| Envio | Formatos | Tamanho |
| --- | --- | ---: |
| Foto | PNG, JPG, WebP, GIF | 12 MB |
| Imagem de reporte de erro | PNG, JPG, WebP, GIF | 8 MB |
| Planta do Mapa 3D | PNG, JPG, WebP | 12 MB |
| Anexo de manutenção | PDF, TXT, PNG, JPG, WebP, GIF | 20 MB |

## Problemas comuns

### O navegador mostra a versão antiga

No menu do Nexus, clique em **Atualizar aplicativo**. Se não resolver, abra o
endereço do Nexus com `/?reset=1` no fim: ele limpa a cópia guardada no navegador
e pede o login de novo.

### Não abre em outro computador ou no celular

1. Abra `http://IP-DO-SERVIDOR:4545/health`. Se não responder, é rede ou firewall.
2. Libere a porta `4545` no firewall do servidor.
3. No celular, use o Wi-Fi da empresa. Redes de visitantes costumam bloquear.

### O login pelo AD parou

Quase sempre é DNS ou certificado. Teste em **Administração → Autenticação (AD)** e
veja *DNS interno*, em [Implantar no Portainer](#implantar-no-portainer).

### A stack não sobe

| Mensagem | O que fazer |
| --- | --- |
| `Defina POSTGRES_PASSWORD` | Informe a senha do banco nas variáveis da stack |
| `password authentication failed` | A senha informada não é a do banco. Veja a [seção 5 do guia do banco](banco.md) |
| `sem acesso de escrita` | Veja [Preparar os volumes da API](#preparar-os-volumes-da-api) |
| Porta em uso | Outro programa usa a 4545. Mude `API_PORT` |

### Erro de coluna ou tabela que não existe

**Não apague o banco.** Reinicie a API e veja no log se alguma coluna não pôde ser
criada. `AUTO_CREATE_TABLES` precisa estar `true`, que é o padrão.

### Todos aparecem com o mesmo IP na auditoria

Falta a variável `FORWARDED_ALLOW_IPS`. Veja
[HTTPS com o Nginx Proxy Manager](#https-com-o-nginx-proxy-manager).

## Apagar tudo em ambiente de teste

> ⚠️ **Nunca faça isto em produção nem para atualizar.** Apaga o banco, as fotos,
> os anexos e as chaves, e **não tem volta**.

```bash
docker compose down -v
docker compose up -d
```

A pasta de backups do servidor e as variáveis da stack continuam. O Nexus sobe
vazio, com um administrador novo.

## Para desenvolvedores

Rodar fora do Docker serve só para desenvolvimento. Sem configuração, usa SQLite:

```bash
pip install -r requirements.txt -c constraints.txt
uvicorn app.main:app --reload --port 4545
```

Testes:

```bash
pip install -r requirements-dev.txt -c constraints.txt
pytest -q
```

Verificações das telas, uma por arquivo:

```bash
for f in tests/check_*.mjs; do node "$f" || echo "FALHOU: $f"; done
```

Ao mudar as telas, aumente o número em `VERSION`, no `frontend/sw.js`, e em
`SW_VERSION`, no `frontend/js/version.js`. É isso que faz os navegadores baixarem a
versão nova.

O banco não usa migrações do Alembic: não rode `alembic upgrade`.
