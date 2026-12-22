# Operação e implantação

Detalhe técnico do Nexus: instalação, Docker, impressão térmica, LDAP, backup,
implantação no servidor e solução de problemas.

> Este arquivo era o README.md antigo. Ele foi **movido inteiro** — nada foi
> resumido nem perdido. O README.md agora é a apresentação do sistema, para
> quem vai usá-lo ou avaliá-lo.

---

O **Nexus** é um sistema web de gestão patrimonial com **dois inventários** (TI e Impressoras),
**QR Code assinado HMAC-SHA256**, **impressão em impressora térmica** por
dispositivo cadastrado (Raspberry Pi / compartilhamento / CUPS), **leitura por
scanner físico**, **permissões granulares por usuário**, **banco de fotos** e
PWA offline-first — em Material Design 3 com tema vermelho.

---

## 1. Funcionalidades

### Navegação
- **Login → Seleção de inventário**: ao entrar, o usuário escolhe qual inventário abrir (cards grandes de TI ou Impressoras). Só aparecem os inventários que ele pode acessar.
- **Menu inicial do inventário**: tela com os módulos disponíveis e o botão **“Trocar inventário”** (volta para a seleção).
- **Botão de menu no topo** em todas as telas, voltando sempre ao menu inicial do inventário.
- Menu lateral (Navigation Rail no desktop / Bottom Nav no mobile) + botão de 3 barras com drawer.

### Inventários
- **Estoque/Ativos**: ativos patrimoniais (patrimônio, S/N, MAC) vs consumíveis (lote + mínimo). Status `estoque | reservado | em_uso | manutencao | descartado | emprestado`.
- **Foto do ativo**: cada ativo pode receber uma imagem do Banco de Fotos, exibida na lista e no cartão de detalhe.
- **Dashboard** por inventário: totais, alocados, manutenção, garantias 30/60/90d; extra TI (SO/RAM/departamento) e extra Impressoras (contador, custo/página, suprimentos baixos).
- **Movimentações** e **Manutenções** (entidade própria, com anexos e transições de status).
- **Atribuição** a colaboradores com **Termo de Responsabilidade em PDF** e **hash SHA-256**.

### QR Code, impressão e leitura
- **QR Code assinado**: payload `TIATIVO:{id}:{ts}:{hmac_b64}` validado no servidor; geração individual e em massa.
- **Dispositivos de impressão cadastráveis** (Administração → Impressão): informe o **hostname** (ex.: `RTAT0001`) e o **compartilhamento** (ex.: `\\RTAT0001\sip`), ou a URL do agente Raspberry, ou a fila do CUPS. Ao imprimir, o operador escolhe o dispositivo e o formato (ZPL/TSPL/PDF).
- **Leitura por scanner físico** (sem câmera): o leitor digita o código e pressiona Enter; também é possível digitar o **patrimônio / nº de série** manualmente. Há o botão “Pronto para leitura”.

### Administração (somente admin)
- **Usuários & permissões**: ao criar/editar um usuário, marque **quais inventários** ele acessa, **quais módulos** ficam liberados e se pode **criar/editar** e **excluir**. O backend aplica as mesmas regras (bloqueio real, não só visual).
- **Dispositivos de impressão**: cadastro e edição do destino de impressão.
- **Banco de Fotos** (estilo Zabbix): envie fotos, marque tags e reutilize nos ativos.

### Relatórios
- **Gráficos de inventário** (SVG puro, sem dependências): status (rosca), categoria, localização, departamento, valor patrimonial, garantias (30/60/90), movimentações por mês (entradas x saídas), manutenções, SO/RAM (TI) e contador/suprimentos (Impressoras).
- **Exportação CSV/PDF** de inventário, ativos por usuário, movimentações, manutenções, garantias e consumíveis abaixo do mínimo + **filtros salvos**.

### Segurança e plataforma
- **JWT** (access 15min + refresh 7d), **bcrypt**, papéis `admin|ti|leitor|auditor` e **permissões por usuário**, rate limit em `/login` e `/scan`, auditoria de mutações (diff + IP), headers de segurança, soft delete (LGPD).
- **PWA** instalável e offline-first (service worker cache-first + fila IndexedDB).

---

## 2. Estrutura

```
estoque-qr/
├── app/
│   ├── main.py            # FastAPI: CORS, headers, routers, static, health
│   ├── config.py          # pydantic-settings (.env)
│   ├── database.py        # engine/sessão SQLAlchemy 2.0
│   ├── core/              # security, deps (roles+permissões), permissoes, rate limit
│   ├── models/            # base, enums, core (usuario/imagem/dispositivo), ti, impressora
│   ├── schemas/           # Pydantic v2 (estrito)
│   ├── services/          # qr_service (HMAC), print_service, audit, pdf, counter
│   └── routers/           # auth, cadastros, dashboard, produtos, ativos,
│                          # movimentacoes, manutencoes, qrcode, print, scanner,
│                          # relatorios, graficos, admin
├── frontend/
│   ├── index.html, styles.css, manifest.json, sw.js, app.js
│   ├── js/                # api, state, router, ui, offline, lookups, charts, views/*
│   └── icons/             # ícones PWA
├── alembic/               # estrutura do Alembic, ainda sem migrações
├── tests/                 # pytest
├── schema.sql             # DDL PostgreSQL 15 (ENUM nativo, MACADDR, triggers)
├── scripts/
│   └── raspberry_print_agent.py
├── docker-compose.yml
├── Dockerfile
└── requirements.txt
```

---

## 3. Rodando do zero (diagnóstico, sem Docker)

> Pré-requisitos: Python 3.11+.

### 3.1 Opção rápida — **removida**

Os scripts `run.bat`, `run.ps1`, `run.sh` e `run-servidor.ps1` **não existem
mais**. Eles subiam a aplicação direto no sistema operacional, sem container.

**Por que saíram:**

- Instalavam dependências que a imagem **não** instalava (foi assim que o
  `pysnmp` do monitor de impressoras funcionava fora do container e falhava
  dentro)
- Duas formas de subir o sistema divergem na primeira semana, e a divergência
  só aparece em produção
- O caminho suportado é o **Docker** — seção 2 deste documento

**Se precisar rodar sem container** (depuração de um problema específico do
host), o equivalente manual é:

```bash
pip install -r requirements.txt
uvicorn app.main:app --host 0.0.0.0 --port 4545
```

Sem promessa de paridade com o container: é ferramenta de diagnóstico, não
caminho de instalação.

Depois abra **http://127.0.0.1:4545** e entre com:

- **E-mail:** o de `SEED_ADMIN_EMAIL` (padrão `admin@empresa.com`)
- **Senha:** a de `SEED_ADMIN_PASSWORD`. Se ficou vazia, o Nexus gera uma
  temporária em `seed_admin_password.txt`, na pasta de segredos

### Acessar de outra máquina (pelo IP)

O servidor sobe escutando em `0.0.0.0` — ou seja, aceita acesso da rede. O
próprio script mostra os endereços:

```
Neste computador :  http://127.0.0.1:4545
Na rede local    :  http://192.168.7.12:4545
```

No celular ou em outra máquina, use o endereço **"Na rede local"**.

Para restringir a este computador apenas (mais seguro): `--host 127.0.0.1`.

**Se outra máquina (ou o celular) não abrir**, verifique nesta ordem:

1. **O firewall do Windows.** O script avisa quando não encontra regra. Libere
   como Administrador:

   ```powershell
   New-NetFirewallRule -DisplayName "Nexus" -Direction Inbound `
       -Protocol TCP -LocalPort 4545 -Action Allow
   ```

2. **Estão na mesma rede?** Compare o IP do computador (acima) com o do celular
   (Configurações → Wi-Fi → detalhes). Precisam começar igual: `192.168.7.x`.

3. **O celular está no Wi-Fi**, e não nos dados móveis?

4. **Wi-Fi de visitantes / isolamento de clientes.** Redes de convidados e
   algumas redes corporativas isolam os dispositivos: o celular não alcança o
   PC. Teste com outro computador na rede com fio.

5. **Teste rápido de conectividade** (no celular, pelo navegador):
   `http://SEU-IP:4545/health` deve responder algo como
   `{"status":"ok","database":true}`. Se não responder nada, é rede/firewall —
   não é o sistema.

### 3.2 Passo a passo manual

```bash
cd estoque-qr

# 1. Ambiente virtual
python -m venv .venv
# Windows:
.venv\Scripts\activate
# Linux/macOS:
source .venv/bin/activate

# 2. Dependências
pip install -r requirements.txt

# 3. Configuração (opcional — já há padrões seguros para dev)
copy .env.example .env        # Windows
# cp .env.example .env         # Linux/macOS

# 4. Sobe a API (cria as tabelas e o usuário admin automaticamente)
uvicorn app.main:app --reload
```

> Não é preciso baixar nenhuma biblioteca de frontend: o scanner usa **leitor
> físico** (teclado) ou digitação manual, e os gráficos são SVG puro — sem
> dependências externas.

> **O `python -m venv` falhou / o venv ficou sem `pip`?** Acontece com o Python
> da Microsoft Store (o `ensurepip` dele falha). Instale o Python do python.org, que instala o
> `pip` via `get-pip.py` automaticamente, ou instale o Python em
> https://www.python.org/downloads/.

> O padrão do `.env.example` usa SQLite (`sqlite:///./estoque.db`) para o dev
> rodar com **zero infraestrutura**. Em produção use PostgreSQL (seção 4).

### Testes

```bash
pip install -r requirements-dev.txt
pytest -q
```

---

## 4. Produção com Docker Compose (PostgreSQL 15)

A API serve o frontend por HTTP. Defina `API_PORT=4545` no ambiente da stack
para publicar a porta 4545 no host. Abra `http://IP-DO-SERVIDOR:4545` e use
`http://IP-DO-SERVIDOR:4545/health` para verificar a API.

Ao atualizar a stack anterior, mantenha o mesmo projeto e os volumes
persistentes. Remova da mesma stack o contêiner antigo `nginx` antes de
publicar a 4545, caso ele esteja usando a porta.

```bash
docker compose up -d --build --remove-orphans
```

### HTTPS com o Nginx Proxy Manager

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

### Preparar os volumes da API

A API roda com UID e GID `10001`. O código e as dependências ficam em um
sistema de arquivos somente leitura. Os volumes de mídia, segredos e backups
permitem gravação. Os arquivos temporários ficam em `/tmp`.

Para uma instalação nova, prepare a pasta indicada em `NEXUS_BACKUP_DIR`.
O exemplo usa `/srv/nexus/backups`. Volumes novos de mídia e segredos já
recebem as permissões da imagem.

```bash
sudo install -d -o 10001 -g 10001 -m 0750 /srv/nexus/backups
```

Em instalações existentes, atualize o mesmo projeto Compose. O serviço
`ajustar-volumes` corrige a propriedade dos arquivos de mídia e segredos e
encerra. A API aguarda a conclusão com sucesso e então inicia como
`10001:10001`. No Portainer, o status **Exited (0)** para esse serviço é normal.

A pasta de backups é um diretório do host. Se ela e os dumps existentes
pertencem ao usuário anterior, confirme que o caminho é exclusivo do Nexus
e ajuste a propriedade para `10001:10001`. No caminho do exemplo, use
`sudo chown -hR 10001:10001 /srv/nexus/backups`. Se o Kopia usa outra conta,
mantenha o acesso de leitura à pasta e aos arquivos por grupo ou ACL.
Se a pasta estiver sem acesso de escrita, a API sobe e **Administração →
Backups** mostra o problema. A criação de backups fica indisponível, e
operações que exigem um backup prévio permanecem bloqueadas.

Se precisar executar o ajuste dos volumes separadamente, use
`docker compose run --rm --no-deps --build ajustar-volumes` no mesmo projeto.

> Estrutura do banco: com `AUTO_CREATE_TABLES=true`, o Nexus cria as tabelas e
> acrescenta colunas novas sozinho a cada subida, sem apagar dados. O projeto
> ainda não tem migrações do Alembic: não rode `alembic upgrade`.
> O `schema.sql` documenta o DDL otimizado de produção (ENUMs nativos, MACADDR,
> JSONB e triggers de manutenção).

---

## 5. Impressão térmica (Windows, Raspberry Pi / CUPS)

Há **três formas** de imprimir. Você escolhe em **Administração → Impressão**,
cadastrando um *Dispositivo de Impressão*.

### 5.1 Fila compartilhada — Windows e Linux (sem Raspberry)

Se a impressora já está **compartilhada** em uma máquina Windows, não precisa de
agente nem de CUPS. O **mesmo cadastro** vale nos dois sistemas:

| Campo | Valor |
|---|---|
| Tipo | **Windows — fila compartilhada** |
| Compartilhamento | `\\DTAT7777\SATO` |
| Formato | `zpl` (Zebra) ou `tspl` (TSC/Elgin) |

O envio é feito com os **bytes crus** (ZPL/TSPL), que é o que uma impressora de
etiquetas entende:

| Sistema | Como o sistema envia |
|---|---|
| **Windows** | Grava os bytes no caminho UNC; o **spooler** entrega à impressora — igual ao clássico `copy /b etiqueta.zpl \\DTAT7777\SATO` |
| **Linux** | Envia pelo **`smbclient`** (protocolo de impressão SPOOLSS), já que no Linux não existe caminho UNC de impressora |

**No Linux**, instale o cliente Samba:

```bash
apt install smbclient        # Debian/Ubuntu
dnf install samba-client     # RHEL/Fedora
```

Se a fila exigir credenciais (o padrão tenta acesso anônimo):

```env
PRINT_SMB_USUARIO=DOMINIO\svc_impressao
PRINT_SMB_SENHA=senha
```

**Requisitos nos dois sistemas:**

1. A impressora precisa estar **compartilhada** na máquina de origem.
2. A conta que executa o sistema precisa ter **permissão de impressão** na fila.
3. Formato **ZPL ou TSPL** — fila crua não entende PDF (o sistema avisa).
4. Não use em container Linux para uma fila Windows **sem** o `smbclient`
   instalado na imagem.

Depois de cadastrar, use **Imprimir teste** para validar.

> **Alternativa no Linux (mais robusta):** criar uma fila no CUPS com a URI
> `smb://usuario:senha@DTAT7777/SATO` e cadastrar o dispositivo com tipo
> **CUPS**. Assim o próprio CUPS cuida das credenciais e do spool.
> A opção "fila compartilhada" no Linux é um atalho que dispensa configurar o CUPS.

### 5.2 Raspberry Pi (ou qualquer Linux) com CUPS

No Raspberry Pi (ou qualquer Linux com CUPS):

```bash
# Instala dependências e o agente
pip install fastapi uvicorn pydantic
# Configure sua impressora térmica no CUPS (lpadmin -p zebra -E -v ... -m raw)
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

Configure o valor gerado como `RPI_PRINT_TOKEN` no ambiente do agente.
Na raiz do projeto, rode `python scripts/raspberry_print_agent.py`. Por
padrão, o agente escuta em `127.0.0.1:9100`.
Para acessar de outro host, publique HTTPS por um proxy reverso no Raspberry
ou configure `RPI_PRINT_HOST`, `RPI_PRINT_TLS_CERT` e `RPI_PRINT_TLS_KEY` para
o agente servir HTTPS diretamente.

No ambiente do Nexus, configure `PRINT_AGENT_URL` com o endereço publicado e
`PRINT_AGENT_TOKENS` com o mesmo segredo, associado à origem do agente.
Inclua a porta quando diferente de 443 e substitua os valores de exemplo.

```dotenv
PRINT_AGENT_URL=https://impressao.exemplo.com:9100
PRINT_AGENT_TOKENS='{"https://impressao.exemplo.com:9100":"SUBSTITUA_PELO_TOKEN_GERADO"}'
```

Para vários agentes, cadastre uma origem e um token para cada um no JSON.
Atualize as URLs dos dispositivos existentes em **Administração → Impressão**.
O certificado deve corresponder ao endereço e ser confiável para o Nexus.
Use HTTP somente para `127.0.0.1` ou `::1`, quando ambos os processos
compartilham o mesmo loopback.

As rotas `POST /print` e `GET /health` exigem `Authorization: Bearer <token>`.
Configure as listas de destinos no agente, separadas por vírgula.

- `RPI_PRINT_QUEUES` lista as filas CUPS autorizadas e vem com `zebra` por padrão.
- `RPI_PRINT_RAW_DESTINATIONS` lista os IPs ou nomes DNS completos das
  impressoras de rede autorizadas, com `:porta` se diferente de 9100. Começa
  vazia e só aceita trabalhos ZPL e TSPL para esses destinos.

O agente limita o corpo JSON de cada trabalho a 12 MiB e recebe até 60
requisições de impressão por minuto por processo. O `GET /health` informa o
estado do agente e as filas CUPS. No firewall do Raspberry, permita a entrada
na porta publicada apenas a partir do Nexus e do monitoramento autorizado.

### systemd (exemplo)

```ini
# /etc/systemd/system/raspberry-print.service
[Unit]
Description=Raspberry Print Agent
After=network.target

[Service]
EnvironmentFile=/etc/nexus-print-agent.env
ExecStart=/usr/bin/python3 /opt/estoque/scripts/raspberry_print_agent.py
Restart=always
User=pi

[Install]
WantedBy=multi-user.target
```

Restrinja o arquivo de ambiente ao administrador do Raspberry.
Se o serviço já estiver instalado com o caminho antigo, atualize o
`ExecStart`, rode `sudo systemctl daemon-reload` e reinicie
`raspberry-print.service`.

---

## 6. Segurança

### Limite de requisições

O Compose sobe um Redis interno para compartilhar os contadores entre as
instâncias da API. Os limites atuais são de 10 tentativas de login por IP,
120 leituras de QR por usuário e 600 requisições gerais por cliente a cada
minuto. Ao atingir o limite, a API responde com HTTP 429 e indica quando tentar
novamente no cabeçalho `Retry-After`.

O volume `redis_rate_limit` guarda os contadores de curta duração. Se o Redis
ficar indisponível, a API registra um aviso e aplica os limites por instância
até a conexão voltar. Fora do Docker, `RATE_LIMIT_REDIS_URL` permite apontar
para um Redis dedicado.

### Limites de fotos e anexos

| Envio | Formatos | Limite por arquivo |
|---|---|---:|
| Banco de fotos | PNG, JPG, WebP, GIF | 12 MB |
| Print de reporte | PNG, JPG, WebP, GIF | 8 MB |
| Planta baixa do Mapa 3D | PNG, JPG, WebP | 12 MB |
| Anexo de manutenção | PDF, TXT em UTF-8, PNG, JPG, WebP, GIF | 20 MB |

A API verifica o conteúdo antes de gravar e usa nomes gerados no servidor.
Os limites também valem para envios em partes. Anexos de manutenção são
fornecidos para download, com acesso vinculado à unidade do registro.

- **Sessões persistentes** no banco. O refresh é rotacionado a cada uso, e
  reutilizar um refresh anterior encerra a sessão. O logout encerra a sessão
  atual, e o encerramento administrativo revoga todas as sessões da conta.
- Após atualizar de uma versão anterior, entre novamente para registrar a
  sessão. Restaurar um backup também exige novo login.
- **bcrypt** para senhas; **HMAC-SHA256** para o QR.
- **Permissões por usuário** (`inventarios`, `modulos`, `pode_escrever`, `pode_excluir`) aplicadas no backend por `require_module` / `require_escrita` / `require_exclusao` — não é só ocultação visual.
- **Papéis** (`admin | ti | leitor | auditor`) definem o padrão; o admin pode ajustar caso a caso.
- **Rate limit** (Redis, com reserva em memória): no login, 10 tentativas por
  minuto por conta e 60 por endereço; na API, 600 requisições por minuto por usuário.
- **Auditoria com cadeia de hashes** (`logs_auditoria`) para as operações
  auditadas. No PostgreSQL, a gravação final usa uma trava transacional e o
  isolamento padrão `READ COMMITTED`. Se o evento falhar, a transação da
  operação é interrompida e o servidor registra `Falha na auditoria`.
  **Administração → Logs → Conferir integridade** indica o primeiro registro
  em que a verificação falhou e informa a quantidade de entradas sem assinatura.
- **Headers** CSP/X-Frame-Options/X-Content-Type-Options. O HSTS fica por conta do proxy HTTPS.
- **LGPD**: soft delete em tudo + exportação de dados via relatórios.

---

## 7. Critérios de aceite (checklist)

- [x] Login com seleção de inventário e retorno ao menu inicial em todas as telas
- [x] CRUD completo nos dois inventários
- [x] QR com HMAC + validação server-side
- [x] Dispositivo de impressão cadastrável (hostname + compartilhamento) e editável no admin
- [x] Impressão individual e em massa
- [x] Leitura por scanner físico (sem câmera) + digitação manual do identificador
- [x] Dashboard com KPIs distintos por inventário
- [x] Manutenção como entidade + histórico + anexos
- [x] Termo PDF com hash de integridade
- [x] Auth JWT + papéis + permissões granulares + auditoria de mutações
- [x] Área de administração: usuários & permissões, impressão e banco de fotos
- [x] Banco de fotos reutilizável e foto vinculada ao ativo
- [x] Relatórios com gráficos de inventário + exportação CSV/PDF
- [x] Assinatura de QR configurável, sem exigir reimpressão de etiquetas
- [x] Login via AD/LDAP por grupo (ex.: `YM_ESTOQUE_TI`) configurável na tela
- [x] Administrador local como exceção (não depende do AD)
- [x] Etiquetas configuráveis com pré-visualização ao vivo, PDF e teste de impressão
- [x] Backup com validação em banco temporário e restauração com travas
- [x] Exportação/importação CSV total com remoção de duplicados
- [x] PWA instalável, offline-first
- [x] Navigation Rail (desktop) / Bottom Nav (mobile)
- [x] Tema vermelho com fundo branco no claro e escuro avermelhado no dark
- [x] Docker Compose sobe tudo com 1 comando

---

## 8. Resetar o sistema (começar do zero)

> Os scripts `reset.bat` e `reset.ps1` **foram removidos** junto com o caminho
> de execução no host. Eles apagavam `estoque.db` e `media/` — arquivos que
> só existem na instalação sem container.

> ⚠️ **Nunca faça isto em produção nem para atualizar o sistema.** O comando
> abaixo apaga o banco, as fotos, os anexos e as chaves, e **não tem volta**.
> Sem as chaves, nem um backup recupera o MFA, as licenças e os QR já impressos.

**Em Docker, começar do zero é apagar os volumes.** Só em ambiente de teste:

```bash
docker compose down -v      # para os containers e remove os volumes
docker compose up -d        # sobe com banco vazio e um administrador novo
```

O `-v` é o que importa: sem ele o `down` apenas para os containers, e o
volume do PostgreSQL continua com os dados.

**O que isso apaga:** o banco (ativos, usuários, movimentações, manutenções,
notificações), o volume `media` (fotos, termos em PDF, anexos) e o volume
`segredos` (as chaves do sistema).

**O que não apaga:** a imagem, o código, as variáveis de ambiente da stack e a
pasta de backups do host.

> **Para apagar só os dados, mantendo a configuração**, pare a stack e remova
> apenas o volume do banco (`pgdata`) no Portainer. Mantenha o volume
> `segredos`: é nele que ficam as chaves geradas no primeiro boot.

Depois do reset, o próximo start recria tudo sozinho, incluindo:

- **E-mail:** o de `SEED_ADMIN_EMAIL` (padrão `admin@empresa.com`)
- **Senha:** a de `SEED_ADMIN_PASSWORD`. Se ficou vazia, o Nexus gera uma
  temporária em `seed_admin_password.txt`, na pasta de segredos

### Resetar também o cache do NAVEGADOR

O reset do servidor **não** limpa o cache do navegador. Depois de resetar, faça
uma destas opções para garantir que ele carregue a versão mais recente:

1. **Mais fácil:** abra o sistema numa **janela anônima / InPrivate** — ela não
   tem service worker nem cache antigos.
2. **Automático:** acesse `http://127.0.0.1:4545/?reset=1` — essa URL limpa o
   service worker, os caches e a sessão local, e recarrega sozinha.
3. **Manual:** `F12` → **Application** → **Service Workers** → *Unregister*;
   e em **Storage** → *Clear site data* → recarregue.

> No menu lateral (botão de 3 barras) existe o item **“Atualizar aplicativo”**,
> que faz a mesma limpeza sem precisar do DevTools.

### Atualizando de uma versão anterior

**Atualizar não apaga dados e não precisa de reset.** Nunca use `down -v` aqui.

1. Faça um backup em **Administração → Backups**.
2. Confira se você tem uma cópia do volume `segredos` fora do servidor.
3. Atualize a stack pelo Portainer (**Pull and redeploy**) ou, na pasta do projeto:

   ```bash
   docker compose up -d --build --remove-orphans
   ```

Na subida, o Nexus cria as tabelas e as colunas que faltarem.

**Vindo de uma versão anterior à 1.0**, confira estas variáveis antes:

- `POSTGRES_PASSWORD` agora é obrigatória. Se você nunca a definiu, o banco foi
  criado com a senha `estoque`: informe esse valor para subir e depois troque
  pela [seção 5 do guia do banco](banco.md).
- Os DNS internos saíram do `docker-compose.yml`. Se o login pelo AD ou as
  impressoras pararem de resolver nomes, siga a parte de DNS da seção 12.

---

## 9. Recursos avançados

### 9.1 Assinatura do QR Code (sem reimprimir etiquetas)

O payload é `TIATIVO:{id}:{timestamp}:{hmac}`. A leitura **sempre resolve o
ativo pelo ID que está dentro do payload** — então etiquetas já impressas
continuam funcionando mesmo que o segredo mude.

| Variável | Para que serve |
|---|---|
| `QR_EXIGIR_ASSINATURA` | `true` (padrão) exige assinatura válida. `false` aceita a etiqueta pelo ID mesmo com assinatura divergente |
| `QR_HMAC_SECRETS_ANTERIORES` | Lista de segredos antigos aceitos na validação (separados por vírgula) — permite **trocar o segredo sem reimprimir nada** |

Toda leitura passa pela auditoria com o campo `assinatura_valida`, então é
possível saber quando alguém usou uma etiqueta sem assinatura conferida.

> **Importante:** guarde o `QR_HMAC_SECRET` junto com o backup. Ele faz parte do
> backup, não só o banco.

### 9.2 Login pelo Active Directory (LDAPS)

Configure o DNS do controlador de domínio e a porta LDAPS em
**Administração → Autenticação (AD)**. A porta padrão é 636. O DNS precisa
constar no certificado do servidor. O Nexus valida a cadeia e o nome do
servidor nas conexões com a conta de serviço e com a conta do usuário.

Para uma CA interna, coloque a cadeia de confiança em PEM em
`NEXUS_LDAP_CA_DIR` no host e aponte `LDAP_CA_FILE` para o caminho dentro do
contêiner, por exemplo `/etc/nexus/ldap-ca/empresa.pem`. Se o campo ficar
vazio, o Nexus usa as autoridades de certificação do sistema.

Preencha a Base DN, a conta de leitura e o filtro de usuário, por exemplo
`(sAMAccountName={usuario})`. Use **Testar conexão** e **Testar login de um
usuário** para validar o diretório. O cadastro de usuários do Nexus determina
quem tem acesso ao produto.

Se a instalação usava LDAP sem TLS ou ignorava o certificado, entre com o
administrador local, corrija o DNS, a porta e a CA, salve e teste. O
administrador local continua usando a senha do Nexus durante essa migração.

> A chave de cifragem é derivada do `JWT_SECRET`. Se você trocar o `JWT_SECRET`,
> a senha da conta de serviço fica ilegível — basta recadastrá-la na tela.

### 9.3 Etiquetas configuráveis

Em **Administração → Etiquetas** você define, com **pré-visualização ao vivo**:

- **Tamanho** (mm) com presets (100×50, 80×40, 60×40, 50×30, 40×25, 30×20)
- **DPI da impressora** — 203/300/600. É o ajuste que mais causa etiqueta saindo
  no tamanho errado: a 203 dpi são 8 dots/mm, a 300 dpi são 11,8
- **QR**: exibir, posição (esquerda/direita), tamanho e correção de erro (L/M/Q/H)
- **Texto**: título, rodapé, prefixo do patrimônio, fonte, alinhamento, margens
- **Campos exibidos**: 17 opções (patrimônio, modelo, série, setor, IP, contador…)

A geometria é calculada **uma única vez** e alimenta ZPL, TSPL, PDF e a
pré-visualização — por isso o que aparece na tela corresponde à impressão.
A tela ainda **avisa quando o texto não cabe** na largura.

Três formas de saída:

- **Imprimir teste** — manda uma etiqueta de exemplo (TIAT0001) no dispositivo escolhido
- **Baixar PDF** — o PDF sai no tamanho exato e pode ser impresso em qualquer
  impressora, inclusive de escritório
- **Impressão normal** — pelo inventário, usando o template do dispositivo

Cada **Dispositivo de Impressão** pode ter o seu template (a portátil e a de
mesa costumam usar etiquetas diferentes).

### 9.4 Backup e restauração

Em **Administração → Backups**:

- Lista dos backups com data, tamanho, versão da app e resumo das tabelas
- Status: último backup e há quantas horas (alerta acima de 72 h)
- **Criar backup agora**, **baixar** e **validar**
- **Restaurar** com as travas: valida num banco temporário → exige a senha do
  admin → exige digitar `RESTAURAR` → **gera um backup do estado atual antes**
- A pasta é definida por `BACKUP_DIR` — aponte para o compartilhamento de rede
  montado no host (ex.: `/mnt/backups`)

A validação restaura o arquivo num **banco temporário**, confere as tabelas
obrigatórias e mostra o que tem dentro ("1523 ativos, 42 usuários") **sem tocar
no banco em uso**. Só depois de você aprovar a troca acontece.

> As **fotos, termos e anexos** ficam na pasta `media/` — o backup do banco não
> os inclui. O sistema avisa isso na tela de restauração.

**Agendando (produção):** um `pg_dump` diário com rotação resolve melhor que
"a cada 3 dias" (o cron não expressa 72 h de forma limpa, e reinicia na virada
do mês). O `pg_dump -Fc` é o formato correto — **copiar o volume do PostgreSQL
cru pode gerar backup inconsistente**.

### 9.5 Exportar / importar CSV

- **Exportar CSV total** baixa um `.zip` com um CSV por tabela + manifesto.
  Usa nomes (patrimônio, SKU, e-mail, nome do departamento) em vez de IDs, para
  o arquivo ser legível e reimportável.
- **Importar CSV** sempre roda primeiro em **simulação**, mostrando o que seria
  feito — novos, duplicados e ignorados por entidade.
- Os **duplicados são removidos** pela chave natural de cada entidade:
  patrimônio (ativos), SKU (produtos), e-mail (usuários), nome (departamentos,
  localizações, fornecedores, categorias), e combinações para movimentações e
  manutenções.
- Opcionalmente, **atualizar** os registros existentes em vez de apenas ignorar.

Esse é o caminho para recuperar dados do dia a dia **sem** restaurar o banco
inteiro — o restore completo fica reservado para recuperação de desastre.

---

### 9.6 Etiquetas em branco (cadastrar depois)

Em **Leitura → Etiquetas em branco** você gera QR Codes **sem dono**: etiquetas
"zeradas", para imprimir, colar no equipamento e cadastrar depois.

1. Informe a **quantidade** e clique em *Gerar etiquetas em branco*. Se houver
   mais de uma planta ativa, o administrador deve selecionar a planta do lote.
2. Escolha o destino: **impressora cadastrada** ou **PDF** (tamanho exato, para
   imprimir em qualquer impressora).
3. Cole a etiqueta no equipamento.
4. Na janela de leitura, leia o código: o sistema abre o **cadastro do
   equipamento já vinculado àquela etiqueta** — basta preencher e salvar.
5. Da próxima vez, o mesmo código abre o ativo normalmente.

Detalhes que valem saber:

- O código impresso é curto e legível (ex.: `JXPM7P5FC8`), **sem caracteres
  ambíguos** (`I`, `O`, `0`, `1`), para permitir digitação manual se o leitor
  falhar.
- Cada etiqueta só pode ser vinculada a **um** ativo da planta do lote. Após o
  vínculo, o acesso à etiqueta acompanha a planta atual do equipamento.
- Etiquetas antigas já vinculadas continuam legíveis na planta atual do ativo.
  Etiquetas antigas livres sem planta ficam disponíveis na visão consolidada.
- A tela mostra quantas etiquetas estão **livres** por lote, e o botão de
  imprimir fica desabilitado quando o lote todo já foi usado.
- O payload das etiquetas em branco é assinado com o **mesmo segredo** do QR
  normal (`QR_HMAC_SECRET`), então as regras de assinatura valem igual.
- O QR Code em branco **continua válido** mesmo se o `QR_HMAC_SECRET` mudar, desde
  que o segredo antigo esteja em `QR_HMAC_SECRETS_ANTERIORES`.

> Dica: gere os lotes em blocos pequenos (10 a 30). Se um lote inteiro for
> perdido ou impresso errado, dá para excluir as etiquetas ainda **livres**.

---

## 10. Levar para o servidor — **apenas por container**

As seções que existiam aqui descreviam a instalação **Windows nativa**:
`publicar.ps1` montava um `.zip`, o servidor instalava Python 3.11 e o
`run-servidor.ps1` registrava a aplicação como serviço do Windows
(`New-Service`, firewall, recuperação automática).

**Tudo isso foi removido**, junto com os scripts de execução e de reset.

**Por que:** eram dois caminhos de instalação, com dependências diferentes.
O `run.ps1` instalava o `pysnmp` do monitor de impressoras; a imagem Docker
não instalava. O resultado é conhecido — funcionava na máquina de quem testou
e falhava no servidor, sem nada no código a apontar.

**O caminho de implantação é um só:** container, publicado pela stack do
Portainer. Veja a **seção 12**.

> `wheels/` (31 MB de pacotes Python, resquício de uma tentativa de build
> offline) também foi removida: o `Dockerfile` voltou a instalar pelo
> `requirements.txt`, e a pasta não era usada por nada.

---

## 12. Implantar no Portainer (Docker)

No Portainer: **Stacks → Add stack → Repository**, informe o repositório
e use `docker-compose.yml` como **Compose path**. A stack monta a imagem a partir
do código, por isso colar só o arquivo no **Web editor** não basta.

A stack usa o DNS do servidor Docker. Se ele não resolver os nomes internos do
Active Directory ou das impressoras, adicione `docker-compose.dns.yml` em
**Additional paths** e defina `NEXUS_DNS_1` e `NEXUS_DNS_2` nas variáveis
da stack. Use os IPs dos dois DNS corporativos acessíveis pelo contêiner.

**Requisitos:**

- Um host Docker **Linux** (ou uma VM Linux). A imagem é `python:3.12-slim`;
  Docker Desktop não roda em Windows Server — nesse caso use uma VM Linux ou o
  recurso de containers Linux do próprio Windows Server.
- **Variável obrigatória** na stack: `POSTGRES_PASSWORD` (o compose para com um
  aviso se ela faltar). `JWT_SECRET` e `QR_HMAC_SECRET` podem ficar vazias: são
  geradas no primeiro boot e guardadas no volume `segredos`.
- **Volumes persistentes** — `pgdata`, `media` e `segredos` já estão declarados,
  e os backups ficam na pasta `NEXUS_BACKUP_DIR` do host. Sem eles,
  fotos, termos, anexos e backups vivem dentro do container e **são perdidos**
  ao recriar a stack.
- Para backup em pasta de rede: monte o compartilhamento **no host** e aponte
  `NEXUS_BACKUP_DIR` para ele.
  Não monte SMB dentro do container (exigiria `SYS_ADMIN`).
- Porta `4545` livre no host, ou outra porta definida em `API_PORT`.

> O banco é o serviço `db` (PostgreSQL 15). A imagem já traz o `pg_dump` e o
> `pg_restore`, então o backup e a restauração funcionam pela tela.

---

## 13. Solução de problemas

### Coleta em segundo plano das impressoras

O serviço `monitor-impressoras` da stack acessa as impressoras por SNMP
(UDP 161) e grava as leituras no mesmo PostgreSQL da API. Ele precisa
alcançar as redes das impressoras e resolver os nomes cadastrados.

No **Monitor de impressoras**, um administrador abre a engrenagem ao lado
de **Coletar de todas** para ajustar o padrão geral e as exceções por planta.
A coleta automática começa desligada. Ative uma planta para validar o
alcance, os intervalos e o tempo das leituras. Use **Coletar agora** para
testar um equipamento pela fila. Os e-mails usam o SMTP e as preferências
de notificações do Nexus.

### "Mudei/atualizei o sistema e o navegador continua mostrando a versão antiga"

O PWA usa **service worker** para funcionar offline. Ele guarda os arquivos em
cache — e uma versão antiga pode ficar presa no navegador.

**Como resolver (1x):**
1. Feche todas as abas do sistema.
2. Abra `http://127.0.0.1:4545` e pressione **Ctrl + Shift + R** (recarga
   forçada, sem cache).
3. Se ainda aparecer a versão antiga: `F12` → aba **Application** →
   **Service Workers** → **Unregister** → **Storage** → **Clear site data** →
   recarregue.

**Como saber em qual versão você está:** a tela de seleção de inventário (e o
menu lateral) mostram **“Versão 2.0.0”** no rodapé. Se não aparecer essa linha,
você ainda está na versão antiga em cache.

### Para quem for alterar o frontend

Sempre que mexer no frontend, **aumente a versão** em dois lugares para forçar
a atualização nos navegadores:

- `frontend/js/version.js` → `APP_VERSION`
- `frontend/sw.js` → `const VERSION = "v3"` (o cache é nomeado `patrimonio-vN`)

Ao mudar a versão do `sw.js`, o service worker novo assume, **apaga os caches
antigos** e a página se recarrega sozinha.

### Erro de banco ("no such column" / "relation does not exist")

O schema mudou e o banco é antigo. **Não apague o banco.** Confira se
`AUTO_CREATE_TABLES` está `true`, reinicie a API e veja no log se alguma coluna
não pôde ser criada.

### "Address already in use" (porta 4545 ocupada)

Já existe uma instância rodando. Feche o outro terminal (`CTRL + C`) ou verifique:

```powershell
Get-NetTCPConnection -State Listen | Where-Object LocalPort -eq 4545
```

### Verificar se o frontend está íntegro

Ferramenta que importa todos os módulos JS e aponta import/export quebrado:

```bash
node tests/check_frontend_modules.mjs
```
