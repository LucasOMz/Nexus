# Agente Nexus

Agente Windows que coleta o inventário da máquina e envia ao Nexus.

## Instalar e conectar por linha de comando

Baixe `NexusAgente-Setup-1.2.0.exe` nos [assets da release](https://github.com/LucasOMz/Nexus/releases/tag/agente-v1.2.0).
Com dois cliques, abre a tela de instalação. Para instalar em silêncio, rode em
um terminal administrativo:

```powershell
.\NexusAgente-Setup-1.2.0.exe --quiet --servidor http://nexus.empresa.local:4545 --codigo SEU-CODIGO-DE-INSTALACAO
```

`--servidor` é o endereço base do Nexus. `--codigo` é **opcional**: sem ele, a
máquina entra na fila de aprovação do Nexus (ou é aprovada sozinha, se a política
permitir); com um código de instalação válido, é aprovada direto. Veja
[Vínculo com o Nexus](#vínculo-com-o-nexus-12). O serviço faz a inscrição e o
primeiro envio automaticamente. Para atualizar um
agente já vinculado, rode só `.\NexusAgente-Setup-1.2.0.exe --quiet`.
Para remover: `.\NexusAgente-Setup-1.2.0.exe --uninstall --quiet`.

Para Linux, consulte a [instalação e configuração pelo terminal](linux/README.md).

### Instalador de teste (sem serviço)

`installer_nexus.exe`, nos mesmos assets, instala só para o usuário atual, sem
administrador e sem serviço: a própria bandeja coleta e envia enquanto o
usuário está conectado. Serve para testar; para o parque, use o `NexusAgente-Setup`.

```powershell
.\installer_nexus.exe --quiet --servidor http://nexus.empresa.local:4545 --codigo SEU-CODIGO-DE-INSTALACAO
```

Sem `--quiet`, abre a janela de instalação. Outras opções: `--sem-inicializacao`
(não inicia com o Windows) e `--uninstall [--quiet] [--purge]`. Códigos de saída:
0 ok, 3 instalado aguardando aprovação no Nexus, 1 falha, 2 uso inválido.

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

# 2. conexão: uma vez (o código é opcional; sem ele, vai para a fila)
.\bin\agente.exe registrar --servidor http://10.0.0.5:4545

# 3. envio: a partir daqui, e o que o servico vai rodar
.\bin\agente.exe enviar
`

**Onde ficam os dados**: veja [Vínculo com o Nexus](#vínculo-com-o-nexus-12).``

---

## Modos

| Modo | O que faz | Precisa de servidor |
|---|---|---|
| `coletar` | lê o hardware e imprime o JSON | não |
| `registrar` | cria a chave e inscreve a máquina (código opcional) | sim |
| `enviar` | envia o inventário com a credencial da sessão | sim |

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

Hoje a comunicação é **HTTP** — para teste em rede controlada. A credencial de
sessão viaja em texto claro.

**Mitigações em vigor**:

- a chave privada nunca sai da máquina; a credencial na rede vale **1 hora**
- cada desafio vale 2 minutos e só uma vez (captura e repetição não servem)
- a credencial **só escreve** no ativo da máquina; não lê inventário, não lista ativos
- o agente só envia — não há superfície de comando

**Plano de migração**: quando o nginx subir, `SERVER` vira `https://` e o
agente passa a validar o certificado. **A regra de validação será: aceita se
(certificado válido no repositório do Windows) OU (impressão digital
guardada na instalação)** — assim a troca não exige reinstalar a frota.

---

## Vínculo com o Nexus (1.2)

A partir da 1.2 **não existe mais token fixo** gravado na máquina:

1. Na primeira conexão o agente cria um par de chaves **ECDSA P-256**:
   no **TPM** quando a máquina tem TPM 2.0; senão no **repositório de chaves de
   máquina do Windows** (CNG, não exportável). Máquina sem TPM funciona igual.
2. Envia só a **chave pública** ao Nexus (`POST /agente/dispositivos`), com o
   hardware básico (hostname, domínio, serial, UUID da placa, IP, MAC, modelo).
3. O Nexus decide pela política de **Administração → Agente Nexus → Configurações**:
   aprova sozinho (máquina no domínio permitido com conta ativa no AD, código de
   instalação válido ou reinstalação do mesmo hardware) ou coloca na **fila de
   aprovação**. Serial duplicado, hostname fora do padrão ou localidade não
   cadastrada sempre vão para a fila e podem ser recusados com motivo.
4. Enquanto espera, a janela do agente mostra **Aguardando aprovação** e o
   **código de conferência** (o mesmo que a TI vê ao lado da máquina na fila).
5. Aprovada, o agente percebe sozinho em 1–2 minutos, assina um desafio com a
   chave e recebe uma **credencial de 1 hora**, renovada sem intervenção. A
   coleta começa na hora.

**Onde ficam os dados:** `%ProgramData%\NexusAgente.Dados\agente.json`, pasta
com acesso só de SYSTEM e Administradores (um usuário comum não lê nem apaga).
Ela guarda o servidor, o número do dispositivo e o nome da chave, **nenhum
segredo**. A chave privada fica no TPM ou em
`%ProgramData%\Microsoft\Crypto\Keys`, também restrita a SYSTEM e Administradores.

**Imagem (WDS / sysprep):** pode instalar o agente na imagem e capturá-la. Cada
máquina gravada com a imagem tem outro SID e outro UUID de placa; o agente
percebe que a configuração veio de outra máquina, cria uma chave nova e se
inscreve de novo. Se o hardware já existe no Nexus (mesmo serial e placa), é
tratado como reinstalação; senão é uma máquina nova. Não há comando a rodar
antes de capturar a imagem.

**Migração do 1.1:** ao atualizar, o agente apresenta o token antigo uma única
vez, o Nexus confere que o serial é o mesmo do vínculo e converte para a chave
(sem passar pela fila). O token antigo deixa de valer.

**Suspensão pelo AD:** com o AD configurado no Nexus, desativar a conta do
computador suspende o vínculo; reativar a conta libera de novo. Cada máquina
pode ser marcada como exceção na ficha do ativo.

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
.\NexusAgente-Setup-1.2.0.exe --quiet --servidor https://nexus.empresa.local --codigo AAAA-BBBB-CCCC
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
| Identidade da máquina protegida | chave no TPM ou no repositório de máquina, pasta só SYSTEM/Administradores |
| Usuário comum não desliga a coleta | o serviço não é controlado pela bandeja |
| Uma instância por máquina | sessões múltiplas não duplicam envio |

O ícone da bandeja é **só interface**: fechá-lo não para a coleta.

### A janela do agente

Clique no ícone (ou Menu Iniciar → Nexus Agente). Uma tela única mostra:
situação, servidor, ativo vinculado, último envio, intervalo de coleta,
**conexão** (endereço + código opcional) e diagnóstico. Enquanto a máquina
espera aprovação, um cartão mostra o código de conferência e as etapas
(inscrita → aprovação da TI → coleta). Não há UAC nem segunda janela:
a bandeja envia o pedido ao serviço por um named pipe local, e o serviço grava.

- **Primeira configuração:** livre para quem está na máquina.
- **Trocar o vínculo de uma máquina já vinculada:** exige a **senha do agente**
  definida no Nexus (Administração → Agente Nexus), validada pelo servidor
  atual. Sem senha definida, a troca pela bandeja fica bloqueada; um
  administrador da máquina pode usar `agente.exe registrar --servidor URL [--codigo CÓDIGO]`.

### Intervalo de coleta

Definido no Nexus, em **Administração → Agente Nexus → Coleta do agente**:
inventário de hardware (15 min a 24 h, padrão 1 h) e softwares instalados
(1 a 168 h). O agente recebe os valores na resposta de cada envio — mudar no
Nexus vale para a frota inteira no ciclo seguinte, sem reinstalar.

### Antivírus e assinatura

Veja [docs/antivirus-e-assinatura.md](docs/antivirus-e-assinatura.md).

### Desinstalar

Por **Aplicativos instalados** ou `NexusAgente-Setup-1.2.0.exe --uninstall --quiet`. **Não remove o ativo no servidor** —
apagar o histórico de um equipamento por causa de uma desinstalação seria
errado. Para impedir novos envios, revogue a máquina em Administração → Agente Nexus → Máquinas.

## Pendente

- [ ] Assinatura de código com o certificado da empresa (o build já suporta: `-CertificadoSha1` / `-CertificadoPfx`)
