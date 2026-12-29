<img src="frontend/icons/logo-256.png" alt="" width="72" height="72">

# Nexus

**Inventário e gestão de patrimônio de TI.** Saiba quais equipamentos a empresa tem, onde estão, com quem estão e quanto custam.

[Vídeo](#vídeo) · [Telas](#telas) · [O que ele faz](#o-que-ele-faz) · [Instalar](#instalar) · [Primeiro acesso](#primeiro-acesso) · [Atualizar](#atualizar) · [Agente](#agente) · [Documentação](#documentação)

## Vídeo

Conheça o Nexus em 10 minutos. Clique na imagem para assistir.

[![Trechos do vídeo de apresentação do Nexus](docs/imagens/video-previa.webp)](https://youtu.be/u9k2r_BCTiw)

## Telas

**Início:** os quatro inventários e o que precisa de atenção.

![Tela Início com computadores, impressoras, smartphones e infraestrutura, e a lista do que precisa de atenção](docs/imagens/inicio.webp)

**Ficha do equipamento:** responsável, local, garantia, QR e a configuração lida pelo agente.

![Ficha de um notebook com responsável, QR code, garantia e dados de hardware](docs/imagens/ficha-ativo.webp)

**Infraestrutura:** o rack desenhado e o mapa da rede, montado com as portas dos switches.

![Rack do CPD com switches, firewall, servidores e storage em suas posições](docs/imagens/infraestrutura-rack.webp)

![Mapa da rede ligando roteador, firewall, switches, pontos de Wi-Fi e câmeras](docs/imagens/infraestrutura-rede.webp)

**Impressoras:** toner, contador e alertas em um só lugar.

![Monitor com seis impressoras, níveis de toner e dois alertas](docs/imagens/monitor-impressoras.webp)

<details>
<summary>Ver mais telas</summary>

**Linhas de celular:** número, chip, custo e quem usa.

![Lista de linhas com operadora, custo por mês, aparelho e pessoa](docs/imagens/linhas-celular.webp)

**Mapa 3D:** os equipamentos de cada sala.

![Sala da TI em 3D, com a lista de equipamentos ao lado](docs/imagens/mapa.webp)

**Relatórios:** 23 assuntos para montar do seu jeito.

![Tela de relatórios com os assuntos disponíveis](docs/imagens/relatorios.webp)

</details>

<sub>Os dados das imagens são fictícios.</sub>

## O que ele faz

| Área | Recursos |
| --- | --- |
| **Computadores** | Cadastro, etiqueta QR, contagem física, transferência, empréstimo e descarte |
| **Impressoras** | Toner, peças e contador de páginas pela rede (SNMP) |
| **Smartphones** | Aparelhos com IMEI, linhas, chips e custo por mês |
| **Infraestrutura** | Racks, portas dos switches, mapas da rede e da energia, avisos de bateria, licença e suporte. Descoberta automática opcional |
| **Entrega e devolução** | Termo em PDF, assinado por link enviado por e-mail |
| **Desligamentos** | O RH informa a saída e a TI confere o que volta, item por item |
| **Software** | Programas instalados e comparação com as licenças compradas |
| **Manutenção e consumíveis** | Ordens de serviço, estoque e aviso de reposição |
| **Financeiro** | Compra, depreciação, garantias, locação e contratos |
| **Relatórios** | Montador com filtros, gráficos, PDF, CSV e envio agendado por e-mail |
| **Tela inicial e TV** | Blocos à sua escolha, modo TV e link de convidado, só para visualização |
| **Organização** | Kanban, calendário, avisos e mapa 3D das salas |
| **Assistente de IA** | Perguntas sobre o inventário, com Ollama ou um serviço externo (opcional) |
| **Administração** | Usuários, perfis por planta, login pelo AD, MFA, auditoria e backup automático |
| **Aparência** | Claro ou escuro, estilo sólido ou vidro, em português, inglês e espanhol |

## Instalar

**Você precisa de:** um servidor Linux com Docker. Os passos abaixo usam o Portainer.

1. No servidor, crie a pasta de backups:

   ```bash
   sudo install -d -o 10001 -g 10001 -m 0750 /srv/nexus/backups
   ```

2. No Portainer, abra **Stacks → Add stack → Repository**. Informe o endereço deste repositório e use `docker-compose.yml` em **Compose path**.

3. Em **Environment variables**, preencha:

   | Variável | O que colocar |
   | --- | --- |
   | `POSTGRES_PASSWORD` | Senha do banco. **Obrigatória.** Use só letras e números |
   | `SEED_ADMIN_EMAIL` | E-mail do primeiro administrador |
   | `NEXUS_BACKUP_DIR` | `/srv/nexus/backups` |

   As outras são opcionais e estão explicadas em [`.env.stack`](.env.stack).

4. Clique em **Deploy the stack** e abra `http://IP-DO-SERVIDOR:4545`.

<details>
<summary>Instalar sem o Portainer</summary>

Baixe o projeto, copie `.env.stack` para `.env`, preencha as mesmas variáveis e execute:

```bash
docker compose up -d --build
```

</details>

**Para usar em produção**, configure o [HTTPS com o Nginx Proxy Manager](docs/operacao.md#https-com-o-nginx-proxy-manager). A câmera do leitor de QR e a instalação no celular só funcionam em HTTPS.

## Primeiro acesso

1. Descubra o nome do contêiner da API, que contém `api`:

   ```bash
   docker ps --format '{{.Names}}'
   ```

2. Veja a senha temporária do administrador:

   ```bash
   docker exec NOME-DO-CONTEINER cat /app/segredos/seed_admin_password.txt
   ```

3. Entre com o e-mail de `SEED_ADMIN_EMAIL`, troque a senha e cadastre a verificação em duas etapas.

4. **Guarde uma cópia das chaves do sistema:**

   ```bash
   docker cp NOME-DO-CONTEINER:/app/segredos ./nexus-segredos
   ```

   > ⚠️ Leve essa pasta para um lugar seguro, fora do servidor e longe dos backups. **O backup não inclui as chaves.** Sem elas, o MFA, as licenças, as senhas de e-mail dos celulares e os QR já impressos deixam de funcionar.

5. Cadastre as plantas, os departamentos e os usuários.

## Atualizar

1. Faça um backup em **Administração → Backups**.
2. No Portainer, abra a stack e use **Pull and redeploy**.

Seus dados continuam no lugar. **Nunca use `docker compose down -v`:** esse comando apaga tudo. Vindo de uma versão anterior à 1.0, veja [o que conferir antes](docs/operacao.md#atualizando-de-uma-versão-anterior).

## Agente

O agente lê o hardware e os programas de cada computador e envia ao Nexus. É opcional.

1. Baixe o instalador na [versão 1.2.0](https://github.com/LucasOMz/Nexus/releases/tag/agente-v1.2.0): `.exe` para Windows ou `.deb` para Linux.
2. No Windows, execute como administrador e informe o endereço do Nexus.
3. Se a máquina não aparecer nos Ativos, aprove-a em **Administração → Agente Nexus → Fila de aprovação**.

Para instalar em vários computadores sem abrir janela, use o PowerShell como administrador:

```powershell
.\NexusAgente-Setup-1.2.0.exe --quiet --servidor https://nexus.suaempresa.com
```

O código de instalação é opcional. Veja [quem é aprovado sozinho](docs/agente.md#quem-é-aprovado-sozinho).

## Perdeu o acesso do administrador?

No servidor, com o mesmo nome de contêiner do primeiro acesso:

```bash
docker exec -it NOME-DO-CONTEINER python -m app.cli redefinir-acesso admin@empresa.com
```

O comando redefine a senha e o MFA e mostra uma senha temporária **uma única vez**. Para redefinir só um deles, use `redefinir-senha` ou `redefinir-mfa`.

## Documentação

- [Operação](docs/operacao.md): HTTPS, backup, impressão e problemas comuns
- [Agente](docs/agente.md): aprovação de máquinas, coleta e problemas comuns
- [Banco de dados](docs/banco-setup.md): configuração, banco externo e troca de senha
- [Software e licenças](docs/software.md)
- [Contratos de locação](docs/locacao.md)
- [Infraestrutura](docs/infraestrutura.md): racks, portas, mapa da rede e descoberta automática
