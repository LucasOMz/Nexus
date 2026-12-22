<img src="frontend/icons/logo-256.png" alt="" width="72" height="72">

# Nexus

**Inventário e gestão de patrimônio de TI.** O Nexus reúne computadores, impressoras, softwares e contratos por planta e departamento. Na ficha de um notebook, a equipe pode consultar a configuração coletada pelo agente, identificar o responsável e abrir o termo de entrega assinado.

[Recursos](#recursos) · [Instalação](#instalação) · [Primeiro acesso](#primeiro-acesso) · [Documentação](#documentação)

## Conheça o sistema

![Visão geral da planta fictícia Aurora, com seis ativos, distribuição por departamento e pendências](docs/imagens/inicio.webp)

<details>
<summary>Ver o notebook NB-0248 na planta baixa</summary>

![Mapa da unidade Aurora com o notebook da Engenharia selecionado e sua ficha ao lado](docs/imagens/planta-baixa.webp)

</details>

<details>
<summary>Ver uma impressora com alerta de toner</summary>

![Monitor com duas impressoras online e a IMP-0015 selecionada, com 12% de toner preto](docs/imagens/monitor-impressoras.webp)

</details>

**Experimente o percurso de um notebook.** A apresentação acompanha a leitura da etiqueta QR, a consulta da ficha e a entrega ao colaborador. Com o repositório no computador, abra `Apresentação/index.html` no navegador. Dentro do Nexus, o mesmo percurso está em **Início → Tour e Novidades**. [Arquivo da apresentação](Apresentação/index.html)

| Para quem | Um exemplo de uso |
| --- | --- |
| Técnicos e almoxarifado | Ler a etiqueta de um notebook, conferir o número de série e registrar um empréstimo com data de devolução. |
| Gestores | Localizar os computadores do departamento na planta baixa ou no Mapa 3D e consultar os custos por forma de aquisição. |
| Administração de TI | Definir o acesso de cada usuário, configurar AD e SMTP, personalizar termos de entrega e gerenciar backups. |
| Auditoria | Conferir quem registrou uma movimentação, quando ocorreu e quais ativos foram envolvidos. |

O acesso a telas e dados depende das permissões e do escopo de cada conta.

## Recursos

| Área | O que você encontra |
| --- | --- |
| **Ativos e inventário físico** | Ficha por patrimônio, hostname ou série. Etiquetas QR em folha ou impressora térmica, contagem física, divergências, transferências e certificado de descarte. |
| **Agente Windows** | Coleta de hardware e software. Na ficha do ativo, usuários autorizados podem solicitar nova coleta, testar a comunicação e consultar o serviço. A coleta em lote mostra progresso e falhas. |
| **Impressoras e consumíveis** | Monitoramento por SNMP, comunicação com a impressora, níveis de toner por cor, peças e contadores. Também é possível abrir o monitor pela planta baixa. |
| **Entrega e manutenção** | Atribuição de responsável, termo de entrega baseado em PDF, checklist por link enviado por e-mail, empréstimos e histórico de manutenção. |
| **Software e licenças** | Instalações por equipamento, versões e comparação com as licenças adquiridas. Chaves de licença ficam cifradas e sua revelação exige permissão. |
| **Financeiro e contratos** | Valor de compra, depreciação, garantias, custos de locação e assinaturas. Os relatórios permitem acompanhar essas despesas por unidade e contrato. |
| **Organização do trabalho** | Quadro Kanban, calendário e avisos para acompanhar atividades e prazos. |
| **Administração e segurança** | Usuários, permissões, MFA, tempo de inatividade, auditoria, backups e integrações. |

### Consultas com o assistente

Uma pergunta como *“Quais computadores do TI em TAT têm o Chrome na versão 120.0.1?”* combina departamento, planta, software e versão. O assistente consulta os dados disponíveis para a conta, permite exportar o resultado em CSV e mantém o histórico conforme o prazo definido pela administração.

Em **Administração → Sistema → Agente de IA**, escolha o provedor, teste a conexão e selecione o modelo. Para usar Ollama, o endereço informado deve ser acessível a partir do contêiner da API. Nessa tela também é possível desativar o chat e definir a retenção. O acesso individual é ajustado no cadastro do usuário.

## Instalação

A implantação usa **Docker com contêineres Linux**. A stack inclui a aplicação web, PostgreSQL e Redis. Para usar o sistema, basta um navegador.

### Pelo Portainer

1. No host Docker, prepare a pasta de backups. Para uma instalação nova usando o caminho do modelo, execute:

   ```bash
   sudo install -d -o 10001 -g 10001 -m 0750 /srv/nexus/backups
   ```

2. Em **Stacks → Add stack → Repository**, informe o repositório e a referência que deseja implantar. Use `docker-compose.yml` como **Compose path**.
3. Configure as variáveis da stack com base no [modelo para Portainer](.env.stack). Defina uma senha exclusiva para `POSTGRES_PASSWORD`, o e-mail inicial em `SEED_ADMIN_EMAIL` e `NEXUS_BACKUP_DIR=/srv/nexus/backups`. A porta padrão é `4545`; para escolher outra, ajuste `API_PORT`.
4. Faça o deploy e abra `http://IP-DO-SERVIDOR:4545`. Para verificar a API, acesse `/health` no mesmo endereço.

### Pelo Docker Compose

Na raiz de uma cópia local do repositório, use o [modelo da stack](.env.stack) como base para o seu `.env`, configure as variáveis descritas acima e prepare a pasta de backups no host. Depois execute:

```bash
docker compose up -d --build
docker compose ps
```

Em uma instalação existente, preserve os volumes, os segredos e as credenciais já em uso. Consulte o [guia de volumes da API](docs/operacao.md#preparar-os-volumes-da-api) antes de alterar caminhos ou permissões.

## Instalação do agente

Baixe `NexusAgente-Setup-1.2.0.exe` nos [assets da versão 1.2.0](https://github.com/LucasOMz/Nexus/releases/tag/agente-v1.2.0). Com dois cliques, abre a tela de instalação; para instalar em silêncio, rode em terminal administrativo:

```powershell
.\NexusAgente-Setup-1.2.0.exe --quiet --servidor http://192.168.7.19:4545 --codigo SEU-CODIGO-DE-INSTALACAO
```

Troque `--servidor` pelo endereço base do Nexus e `--codigo` pelo código gerado em **Administração → Sistema → Agente Nexus**. Para atualizar uma máquina já vinculada, rode só `--quiet`; para remover, `--uninstall --quiet`. Para Linux, instale o `nexus-agente_1.2.0_all.deb` dos mesmos assets.

## Primeiro acesso

1. Entre com o e-mail de `SEED_ADMIN_EMAIL`. Se deixou `SEED_ADMIN_PASSWORD` vazia na primeira instalação, a senha temporária fica em `/app/segredos/seed_admin_password.txt` no contêiner da API.
2. Troque a senha temporária e conclua o cadastro da verificação em duas etapas quando solicitado.
3. Cadastre **plantas e departamentos**, crie os usuários e defina o escopo de acesso.
4. Cadastre ou importe um equipamento. Imprima a etiqueta QR e faça uma leitura para conferir se ela abre a ficha correta.

### Perdeu o acesso do administrador?

Se o único administrador perdeu o celular do MFA ou esqueceu a senha, destrave pelo servidor, na pasta do `docker-compose.yml`:

```bash
docker compose exec api python -m app.cli redefinir-mfa    admin@empresa.com   # só o MFA
docker compose exec api python -m app.cli redefinir-senha  admin@empresa.com   # senha temporária
docker compose exec api python -m app.cli redefinir-acesso admin@empresa.com   # senha e MFA
```

O comando pede para redigitar o e-mail, encerra as sessões abertas e registra a ação na auditoria. A senha temporária aparece **uma vez**, na saída do comando. No próximo login o sistema pede uma senha nova e, quando o MFA foi redefinido, o cadastro dele de novo. `--reativar` libera uma conta desativada. Contas do AD só têm o MFA redefinido: a senha delas é a da rede.

## Documentação

- [Operação e implantação](docs/operacao.md) — volumes, impressão térmica, etiquetas, backup e restauração.
- [Software e licenças](docs/software.md) — cadastro, instalações e comparação com o licenciamento.
- [Contratos de locação](docs/locacao.md) — cálculo mensal, devolução e opção de compra.
- [Stack de produção](docker-compose.yml) · [Stack de testes](docker-compose.test.yml) — serviços e configurações de cada ambiente.
