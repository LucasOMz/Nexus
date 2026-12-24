# Agente Nexus

O agente é um programa instalado em cada computador. Ele lê o hardware e os
programas da máquina e envia ao Nexus. É a única fonte do inventário automático
e funciona em **Windows 10/11** e em **Linux** (Ubuntu 22.04+ e Debian 12+).

Este guia é para quem administra o Nexus. Para instalar em muitas máquinas, veja:

- [Instalação silenciosa no Windows](../Agente-Nexus/docs/instalacao-silenciosa.md): GPO, SCCM e Intune
- [Agente para Linux](../Agente-Nexus/linux/README.md)
- [Antivírus e assinatura](../Agente-Nexus/docs/antivirus-e-assinatura.md)

## Como funciona

1. O agente é instalado com o endereço do Nexus.
2. Ele cria uma chave própria e se apresenta ao Nexus.
3. O Nexus aprova a máquina sozinho ou a coloca na **fila de aprovação**.
4. Depois de aprovado, o agente envia o inventário no intervalo definido no Nexus.

O agente só envia. Ele não abre portas no computador e não executa comandos
livres: aceita apenas três pedidos do Nexus, que são coletar agora, testar a
comunicação e informar a situação do serviço.

## Instalar a primeira máquina

1. Baixe o instalador na [versão 1.2.0](https://github.com/LucasOMz/Nexus/releases/tag/agente-v1.2.0).
2. Execute como administrador e informe o endereço do Nexus.
3. No Nexus, abra **Administração → Agente Nexus → Fila de aprovação**.
4. Confira se o código mostrado na janela do agente é o mesmo da fila e clique em **Aprovar**.

A primeira coleta começa em um ou dois minutos.

## Quem é aprovado sozinho

As regras ficam em **Administração → Agente Nexus → Configurações**:

| Regra | Padrão |
| --- | --- |
| Máquina do domínio permitido, com conta ativa no AD | Ligada. Precisa do AD configurado no Nexus |
| Mesma máquina, formatada ou com o agente reinstalado | Ligada |
| Máquina com código de instalação válido | **Desligada** |
| Exigir código de instalação de todas as máquinas | Desligada |
| Suspender quando a conta do computador for desativada no AD | Ligada |

> O código de instalação só aprova sozinho se a regra do código estiver ligada.
> Com ela desligada, a máquina vai para a fila mesmo com o código certo.

Estes casos **sempre** esperam a decisão de alguém:

- número de série repetido ou genérico, como `To be filled by O.E.M.`;
- máquina que já foi revogada;
- nome fora do padrão das localidades, localidade não cadastrada ou diferente da planta do código;
- planta inativa ou nenhuma planta cadastrada.

## O ativo no Nexus

O número de série liga a máquina ao ativo:

- **Já existe um ativo com esse número:** a aprovação vincula a máquina a ele.
- **Não existe:** a aprovação cria o ativo com os dados coletados.

Desinstalar o agente não apaga o ativo. Excluir o ativo no Nexus não desinstala
o agente: ele se apresenta de novo.

## Intervalo de coleta

Fica em **Administração → Agente Nexus → Configurações** e vale para todas as máquinas:

| Coleta | De | Até | Padrão |
| --- | --- | --- | --- |
| Hardware | 15 minutos | 24 horas | 1 hora |
| Programas instalados | 1 hora | 168 horas | 1 hora |

Para coletar na hora, use as ações do agente na ficha do ativo. O pedido espera
até 24 horas pela máquina. Quem não é administrador precisa da permissão
**Ações remotas do agente**.

## O que é coletado

Nome, número de série, fabricante, modelo, processador, memória, discos, vídeo,
monitores, sistema, rede (IP e MAC), usuário conectado e programas instalados.
O agente não lê documentos, navegador, teclado nem tela.

## Segurança

- **Não existe senha igual para todas as máquinas.** Cada uma cria a sua chave, guardada no chip TPM quando ele existe. O Nexus recebe só a parte pública.
- **O acesso do agente vale 1 hora** e é renovado sozinho. Ele só grava o inventário daquela máquina.
- **Máquina perdida ou roubada:** revogue em **Administração → Agente Nexus → Máquinas**. Ela deixa de enviar na hora.
- **Use HTTPS.** Em HTTP, o inventário e o acesso de 1 hora passam abertos pela rede.
- **Senha do agente:** impede que alguém troque o endereço do Nexus pela janela do agente.

## Problemas comuns

| O que aparece | O que fazer |
| --- | --- |
| **Aguardando aprovação** | Aprove a máquina na fila do Nexus |
| **Serial duplicado** | Dois computadores informam o mesmo número. Confira os dois antes de aprovar |
| **Hostname fora do padrão** | Escolha a planta ao aprovar ou cadastre a localidade |
| **AD não configurado** | Configure o AD ou aprove pela fila |
| **Suspensa** | A conta do computador está desativada no AD. Reative a conta ou marque a máquina como exceção |
| `codigo_obrigatorio` | A regra que exige código está ligada. Informe um código válido |
| A máquina parou de enviar | Veja se o serviço **NexusAgente** está em execução e se o computador abre o endereço do Nexus |
| O antivírus bloqueou | Veja [Antivírus e assinatura](../Agente-Nexus/docs/antivirus-e-assinatura.md) |
