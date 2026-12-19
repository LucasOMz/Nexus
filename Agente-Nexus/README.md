# Agente Nexus

Agente Windows que coleta o inventário da máquina e envia ao Nexus.

## Instalar e conectar por linha de comando

Baixe `NexusAgente-Setup-1.1.0.exe` nos [assets da release](https://github.com/LucasOMz/Nexus/releases/tag/agente-v1.1.0).
Com dois cliques, abre a tela de instalação. Para instalar em silêncio, rode em
um terminal administrativo:

```powershell
.\NexusAgente-Setup-1.1.0.exe --quiet --servidor http://192.168.7.19:4545 --codigo SEU-CODIGO-DE-INSTALACAO
```

`--servidor` é o endereço base do Nexus e `--codigo` é o código de instalação
gerado em **Administração → Sistema → Agente Nexus**. Informe os dois juntos.
O serviço faz o vínculo e o primeiro envio automaticamente. Para atualizar um
agente já vinculado, rode só `.\NexusAgente-Setup-1.1.0.exe --quiet`.
Para remover: `.\NexusAgente-Setup-1.1.0.exe --uninstall --quiet`.

Para Linux, consulte a [instalação e configuração pelo terminal](linux/README.md).

### Instalador de teste (sem serviço)

`installer_nexus.exe`, nos mesmos assets, instala só para o usuário atual, sem
administrador e sem serviço: a própria bandeja coleta e envia enquanto o
usuário está conectado. Serve para testar; para o parque, use o `NexusAgente-Setup`.

```powershell
.\installer_nexus.exe --quiet --servidor http://192.168.7.19:4545 --codigo SEU-CODIGO-DE-INSTALACAO
```

Sem `--quiet`, abre a janela de instalação. Outras opções: `--sem-inicializacao`
(não inicia com o Windows) e `--uninstall [--quiet] [--purge]`. Códigos de saída:
0 ok, 3 instalado com vínculo pendente, 1 falha, 2 uso inválido.

**Estado atual**: coletor, registro e envio funcionando.

---

## Compilar

```powershell
powershell -ExecutionPolicy Bypass -File .\build.ps1
```

Gera `bin\agente.exe` (~13 KB).

**Sem SDK, sem NuGet, sem Runtime extra.** Usa o `csc.exe` do .NET Framework
4.0, que existe em qualquer Windows 10. A limitação é **C# 5** — sem
interpolação de string, sem membros de expressão.

```powershell
.\build.ps1 -Rodar      # compila e já roda "coletar"
```

## Rodar

```powershell
# 1. diagnostico: imprime o JSON, sem servidor
.\bin\agente.exe coletar

# 2. registro: uma vez, com o codigo gerado no painel
.\bin\agente.exe registrar --servidor http://10.0.0.5:4545 --codigo AAAA-BBBB-CCCC

# 3. envio: a partir daqui, e o que o servico vai rodar
.\bin\agente.exe enviar
`

**Onde ficam os dados**: %ProgramData%\Nexus\agente.json.
O servidor em texto claro; o **token cifrado com DPAPI de maquina**. Copiar o
arquivo para outro PC nao funciona — e o ponto.``

---

## Modos

| Modo | O que faz | Precisa de servidor |
|---|---|---|
| `coletar` | lê o hardware e imprime o JSON | não |
| `registrar` | troca o código de instalação pelo token | **sim** — a construir |
| `enviar` | envia o inventário com o token | **sim** — a construir |

---

## O que é coletado

| Campo | Origem |
|---|---|
| serial | `Win32_BIOS.SerialNumber` — **filtrado** |
| hostname | `Environment.MachineName` |
| usuario | `Win32_ComputerSystem.UserName` |
| fabricante, modelo | `Win32_ComputerSystem` |
| cpu | `Win32_Processor` |
| ram_gb | soma de `Win32_PhysicalMemory` |
| armazenamento_gb | soma de `Win32_DiskDrive` |
| so | `Win32_OperatingSystem` |
| dominio | `Win32_ComputerSystem.Domain` |
| bios_versao | `Win32_BIOS.SMBIOSBIOSVersion` |
| placa_mae | `Win32_BaseBoard` |
| discos[] | `Win32_DiskDrive` — modelo, série, GB, tipo |
| rede[] | `Win32_NetworkAdapterConfiguration` — MAC, IPs |
| monitores[] | `WmiMonitorID` (`root\wmi`) — fabricante, modelo, série |
| gpu | `Win32_VideoController` |
| uptime_horas | `LastBootUpTime` |

**1,2 KB** numa estação típica. Sem lista de software — decisão consciente:
quadruplica o payload e envelhece rápido.

---

## O serial é filtrado de propósito

Estes valores são tratados como **ausência de serial**:

```
"", "0", "00000000", "To be filled by O.E.M.", "To Be Filled By O.E.M.",
"Default string", "None", "System Serial Number", "Not Specified", "N/A",
"VMware-*", "0000-0000-*"
```

**Placa-mãe de montagem própria devolve `To Be Filled By O.E.M.`** — foi o
que apareceu na primeira máquina de teste (ASRock B450M). Máquina que cair
nisso **não tem identificador** e precisa entrar na **fila de cadastro** do
painel, onde alguém escolhe MAC, hostname ou patrimônio.

> **Sem esse filtro**, quarenta máquinas brancas casariam todas com o mesmo
> serial e virariam uma só no inventário.

---

## Segurança

**O agente nunca abre porta.** Só faz `POST` para fora.

**Ele não aceita comando do servidor** — não há canal de entrada. Um impostor
na rede não tem o que mandar esta máquina fazer.

**Não acessa dado do usuário.** WMI e registro apenas.

### ⚠️ Dívida técnica conhecida: HTTP

Hoje a comunicação é **HTTP** — para teste em rede controlada. O token viaja
em texto claro.

**Mitigações em vigor**:

- token de 32 bytes aleatórios, válido para **um** ativo
- o token **só escreve**; não lê inventário, não lista ativos
- o agente só envia — não há superfície de comando

**Plano de migração**: quando o nginx subir, `SERVER` vira `https://` e o
agente passa a validar o certificado. **A regra de validação será: aceita se
(certificado válido no repositório do Windows) OU (impressão digital
guardada na instalação)** — assim a troca não exige reinstalar a frota.

---

## Fluxo de instalação (a construir)

```
1. Painel gera código de instalação (ex.: A7K2-9F3M-QX81, validade 48 h)
2. Instalador recebe: SERVER=... CODIGO=...
3. agente.exe registrar  →  POST /agente/registrar { codigo, serial }
4. Servidor valida e devolve o token único da máquina
5. Agente guarda o token com DPAPI (escopo de máquina)
6. agente.exe enviar     →  POST /agente/inventario (a cada 12 h)
```

**O código de instalação nunca é guardado** — é portão de entrada, não
credencial de operação.

**DPAPI** e não arquivo de config: uma chave em texto pode ser copiada para
outra máquina e funcionar; a protegida por DPAPI só é decifrável **naquela
máquina**.

---

## Escala alvo

**3.000 máquinas**, Windows 10+. Três ajustes que isso exige:

| Ajuste | Por quê |
|---|---|
| **Jitter de ±30 min** no intervalo | senão 3.000 máquinas coletam às 8h em ponto |
| **Código de frota** (1 código, N usos) | gerar 3.000 códigos é inviável |
| **Backoff com jitter** no retry | servidor fora + 3.000 agentes batendo = negação de serviço |

---

## Instalar

A distribuição é **só o instalador `.exe`** (`dist\NexusAgente-Setup-<versão>.exe`,
gerado por `build-setup.ps1`). Ele traz o MSI dentro e o executa em silêncio:
quem instala vê a tela do Nexus, e o Windows Installer continua cuidando do
serviço, da atualização e da remoção. Instalação silenciosa, já vinculada:

```powershell
.\NexusAgente-Setup-1.1.0.exe --quiet --servidor https://nexus.empresa.local --codigo AAAA-BBBB-CCCC
```

Detalhes, atualização e remoção em [docs/instalacao-silenciosa.md](docs/instalacao-silenciosa.md).

**O instalador instala:**

1. `C:\Program Files\Nexus\Agente\agente.exe`
2. o serviço **NexusAgente** (LocalSystem, início automático) — quem coleta e envia
3. o ícone da bandeja no logon de cada usuário (`HKLM\...\Run`, `--logon`)
4. o atalho **Nexus Agente** no Menu Iniciar

> `instalar.ps1` / `desinstalar.ps1` são do desenho antigo (tarefas
> agendadas) e não devem ser usados em máquinas com o agente atual.

### Por que um serviço

| Necessidade | Por que exige serviço |
|---|---|
| Coletar sem ninguém logado | servidores, salas de reunião, máquinas no boot |
| Coleta imediata pedida no Nexus | o agente consulta ações a cada minuto |
| Credencial da máquina protegida | token com DPAPI de máquina, pasta só SYSTEM/Administradores |
| Usuário comum não desliga a coleta | o serviço não é controlado pela bandeja |
| Uma instância por máquina | sessões múltiplas não duplicam envio |

O ícone da bandeja é **só interface**: fechá-lo não para a coleta.

### A janela do agente

Clique no ícone (ou Menu Iniciar → Nexus Agente). Uma tela única mostra:
situação, servidor, ativo vinculado, último envio, intervalo de coleta,
**conexão** (endereço + código) e diagnóstico. Não há UAC nem segunda janela:
a bandeja envia o pedido ao serviço por um named pipe local, e o serviço grava.

- **Primeira configuração:** livre para quem está na máquina.
- **Trocar o vínculo de uma máquina já vinculada:** exige a **senha do agente**
  definida no Nexus (Administração → Agente Nexus), validada pelo servidor
  atual. Sem senha definida, a troca pela bandeja fica bloqueada; um
  administrador da máquina pode usar `agente.exe registrar --servidor URL --codigo CÓDIGO`.

### Intervalo de coleta

Definido no Nexus, em **Administração → Agente Nexus → Coleta do agente**:
inventário de hardware (15 min a 24 h, padrão 1 h) e softwares instalados
(1 a 168 h). O agente recebe os valores na resposta de cada envio — mudar no
Nexus vale para a frota inteira no ciclo seguinte, sem reinstalar.

### Antivírus e assinatura

Veja [docs/antivirus-e-assinatura.md](docs/antivirus-e-assinatura.md).

### Desinstalar

Por **Aplicativos instalados** ou `NexusAgente-Setup-1.1.0.exe --uninstall --quiet`. **Não remove o ativo no servidor** —
apagar o histórico de um equipamento por causa de uma desinstalação seria
errado. Para impedir novos envios, revogue o token em Administração → Agente Nexus.

## Pendente

- [ ] Assinatura de código com o certificado da empresa (o build já suporta: `-CertificadoSha1` / `-CertificadoPfx`)
