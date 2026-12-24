# Banco de dados — configuração para subir

Guia curto, na ordem em que se faz. **Só o necessário para o sistema subir.**

> Para o *porquê* de cada decisão, e para o que fazer depois do primeiro
> acesso, veja `docs/banco.md`. Este aqui é só o passo a passo.

---

## 1. Antes de subir: escolha o cenário

### A. PostgreSQL do compose — **o padrão, nada a fazer**

O `docker-compose.yml` já cria o banco e o usuário. Você só escolhe a senha,
na seção 3.

**Vá para a seção 2.** Não precisa de nada nesta etapa.

---

### B. PostgreSQL externo (outro servidor, RDS, Azure, Neon)

O Nexus **cria as tabelas, não o banco**. No servidor do banco, rode:

```sql
CREATE DATABASE nexus;
CREATE USER nexus WITH PASSWORD 'sua-senha';
GRANT ALL PRIVILEGES ON DATABASE nexus TO nexus;
\c nexus
GRANT ALL ON SCHEMA public TO nexus;
```

**O último `GRANT` é o que mais falta.** Sem ele o sistema sobe e falha na
primeira criação de tabela, com `permission denied for schema public`.

**Se a senha tiver** `@ : / # ? %` **ou espaço**, codifique:

```bash
python -c "import urllib.parse; print(urllib.parse.quote('SUA-SENHA', safe=''))"
```

**Teste antes de seguir** — se o `psql` não conecta daqui, o Nexus também não:

```bash
psql "postgresql://nexus:senha@10.0.0.50:5432/nexus" -c "select 1;"
```

---

## 2. No servidor: criar a pasta de backups

**Banco, mídia e segredos ficam em volumes do Docker** — o Docker gerencia, e
você não precisa mexer.

**Só o backup fica em pasta do host**, porque é o único que o Kopia precisa
alcançar por caminho:

```bash
sudo install -d -o 10001 -g 10001 -m 0750 /srv/nexus/backups
```

O usuário da API tem UID e GID `10001`. Para uma instalação existente,
siga o [ajuste de propriedade dos volumes](operacao.md#preparar-os-volumes-da-api).

**No Kopia**, aponte o backup para **`/srv/nexus/backups`** e só.

### Por que só o backup

O Kopia copia os **arquivos `.dump`** que o Nexus grava com `pg_dump`. O banco
em si **entra no backup como dump**, não como arquivos soltos.

> Copiar `pgdata` com o banco rodando é arriscado: os arquivos mudam enquanto
> são lidos, e o conjunto pode ficar incoerente de um jeito que o PostgreSQL
> não recupera. O dump é uma foto consistente, feita pelo próprio banco.

---

## 3. No Portainer: variáveis da stack

**Stacks → sua stack → Environment variables → Advanced mode**

### Cenário A — banco do compose

```ini
# A senha é obrigatória. Use só letras e números.
POSTGRES_USER=estoque
POSTGRES_PASSWORD=SENHA-FORTE-AQUI
POSTGRES_DB=estoque

SEED_ADMIN_EMAIL=admin@empresa.com
SEED_ADMIN_PASSWORD=
```

**Só isso.** `DATABASE_URL` vazio faz o compose montar a conexão.

`NEXUS_BACKUP_DIR` também precisa estar definido — é a pasta do host onde os
dumps caem, e o caminho que o Kopia vai encontrar. Use o mesmo da seção 2
(`/srv/nexus/backups`).

### Cenário B — banco externo

```ini
DATABASE_URL=postgresql+psycopg://nexus:senha@10.0.0.50:5432/nexus
POSTGRES_PASSWORD=QUALQUER-SENHA

SEED_ADMIN_EMAIL=admin@empresa.com
SEED_ADMIN_PASSWORD=
```

O serviço `db` do compose sobe vazio e não é usado. Mesmo assim ele exige
`POSTGRES_PASSWORD`: informe qualquer senha.

> **Mantenha o `+psycopg`.** Sem ele o SQLAlchemy procura `psycopg2`, que não
> está instalado, e o erro não menciona banco nenhum.

### Variáveis que você **não** define

```ini
JWT_SECRET=            # deixe vazio
QR_HMAC_SECRET=        # deixe vazio
NEXUS_CHAVE_LICENCAS=  # deixe vazio
CORS_ORIGINS=          # deixe vazio
```

**Os três segredos são gerados no primeiro boot** e guardados no volume
`segredos`. **`CORS_ORIGINS` vazio é o normal** — o frontend é servido pela
mesma aplicação, então não há requisição cross-origin.

Arquivo pronto para colar: **`.env.stack`**

---

## 4. Deploy e conferência

**Deploy the stack.** Depois, três checagens:

**a) O container subiu?**
```bash
docker ps --filter name=api
```

**b) Qual banco ele está usando?**
```bash
docker exec <container_api> python -c \
  "from app.config import settings; print(settings.database_url.split('@')[-1])"
```

Mostra só o servidor e o nome do banco, sem a senha. Se apontou para banco
externo e apareceu `db:5432`, a stack não pegou o `DATABASE_URL`.

**c) As tabelas nasceram?**
```bash
docker exec -it <container_db> psql -U estoque -d estoque -c '\dt'
```

Devem aparecer cerca de **70 tabelas**. No log da API deve aparecer `Planta padrão criada`.

Acesse o Nexus e entre com `SEED_ADMIN_EMAIL`. Se `SEED_ADMIN_PASSWORD`
estiver vazia, consulte `/app/segredos/seed_admin_password.txt` no volume de
segredos. Para fornecer sua própria senha temporária, use uma credencial
exclusiva de 16 a 72 bytes. O primeiro acesso exige troca de senha e cadastro
da verificação em duas etapas.

O `JWT_SECRET` também protege os segredos dos autenticadores. Preserve-o no
volume de segredos e no procedimento de recuperação do servidor.

Em uma instalação existente com a senha padrão antiga no administrador
inicial, a atualização em produção substitui essa senha pela configuração
válida atual ou pela credencial gerada no volume. Remova o valor padrão
antigo da configuração da stack antes de atualizar.

---

## 5. Se não subir

| Mensagem no log | Causa | Correção |
|---|---|---|
| `password authentication failed` | senha do banco ≠ variável | `ALTER USER` no banco **e** a variável (ver `banco.md` §5) |
| `could not translate host name` | `DATABASE_URL` aponta para host que não resolve | conferir IP/nome |
| `database "nexus" does not exist` | o banco não foi criado | seção 1B |
| `permission denied for schema public` | falta o `GRANT` | seção 1B, último comando |
| `ModuleNotFoundError: psycopg2` | falta o `+psycopg` na URL | corrigir a URL |
| `DATABASE_URL aponta para SQLite, mas ENV=production` | URL sem banco definido | seção 1, escolher A ou B |
| `Defina POSTGRES_PASSWORD nas variaveis da stack` | a senha do banco não foi informada | seção 3 |
| Reinicia em loop, log sem erro | banco inacessível | `docker logs <container_api> --tail 50` |

---

## 6. Trocar a senha do banco depois

**A senha real fica no banco, não na variável.** Mudar só a variável quebra a
conexão.

```bash
# 1. no banco
docker exec -it <container_db> psql -U estoque -d estoque -c \
  "ALTER USER estoque WITH PASSWORD 'senha-nova';"

# 2. na stack
#    POSTGRES_PASSWORD=senha-nova
# 3. redeploy
```

**As duas coisas, nesta ordem.**

---

## Antes de qualquer atualização de imagem

```bash
docker exec -it <container_db> pg_dump -U estoque -Fc -d estoque > antes.dump
```

Faça também uma cópia do volume `segredos`: o backup do banco não inclui as
chaves. **O backup interno do Nexus fica no mesmo servidor**, então copie a pasta
de backups para outro lugar.
