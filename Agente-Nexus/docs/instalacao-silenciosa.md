# Instalação silenciosa do Agente Nexus

Como instalar, configurar e remover o agente em massa, sem interação.

## Pacote atual: NexusAgente-Setup-1.2.0.exe

Um único `.exe`: com dois cliques, abre a tela de instalação; com `--quiet`, instala sem interface. Execute em uma sessão elevada ou pela conta SYSTEM. Para instalar e conectar automaticamente:

```cmd
NexusAgente-Setup-1.2.0.exe --quiet --servidor http://nexus.empresa.local:4545 --codigo SEU-CODIGO-DE-INSTALACAO
```

`--servidor` é o endereço base do Nexus, sem `/#/home`. `--codigo` é **opcional** (1.2): com um código de instalação válido, gerado em **Administração → Agente Nexus**, a máquina é aprovada direto **se a regra "Aprovar quem instalou com código de instalação válido" estiver ligada** na aba Configurações (vem desligada); sem ele, entra na fila de aprovação do Nexus, ou é aprovada sozinha se estiver no domínio permitido e a política permitir.

Para atualizar um agente já vinculado, execute só `NexusAgente-Setup-1.2.0.exe --quiet`. O serviço faz o vínculo e o primeiro envio em segundo plano.

> O MSI continua existindo, mas **dentro** do `.exe`: o Setup o extrai para uma pasta temporária, executa `msiexec /qn` e apaga a cópia. Serviço, atualização e remoção seguem a cargo do Windows Installer.

---

## Antes de começar

| Item | |
|---|---|
| **Pacote** | `NexusAgente-Setup-1.2.0.exe` (assets da release) |
| **Requisitos** | Windows 10 ou 11, .NET Framework 4.0+, administrador |
| **Servidor** | Nexus com o intervalo de coleta em Administração → Agente Nexus |

Execute o instalador com uma conta administradora ou por SYSTEM. A bandeja abre na sessão do usuário.

---

## 1. Instalar

### Comando básico

```cmd
NexusAgente-Setup-1.2.0.exe --quiet --servidor http://nexus.empresa.local:4545 --codigo SEU-CODIGO-DE-INSTALACAO
```

### Log

Todo `--quiet` grava o log detalhado do Windows Installer em `%TEMP%\NexusAgente-Setup.log` (o `%TEMP%` de quem executa; pela conta SYSTEM, `C:\Windows\Temp`).

### O que é instalado

```
C:\Program Files\Nexus\Agente\agente.exe
```

E criado:

| | |
|---|---|
| **Serviço** | `NexusAgente` — automático, inicia na instalação |
| **Inicialização do Windows** | Abre a bandeja na sessão do usuário ao fazer logon |
| **Registro** | `HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\NexusAgente` |
| **Menu Iniciar** | `Nexus → Nexus Agente` |

### Opções da linha de comando

| Opção | Efeito |
|---|---|
| `--quiet` | sem interface (não reinicia o Windows) |
| `--servidor URL --codigo CÓDIGO` | vincula ao Nexus durante a instalação |
| `--uninstall` | remove o agente, qualquer que seja a versão instalada |

### Códigos de saída

| Código | Significado |
|---|---|
| `0` | concluído |
| `3010` | concluído, o Windows pede reinício |
| `2` | uso inválido (endereço ou código malformado) |
| `1` | falha antes de chamar o Windows Installer |
| outro | código do Windows Installer (`1603`, `1618`…; veja a seção 7) |

## 2. Vincular na instalação

```cmd
NexusAgente-Setup-1.2.0.exe --quiet --servidor https://nexus.empresa.local --codigo AAAA-BBBB-CCCC
```

Gere o código em **Administração → Agente Nexus**. Você pode usar um código de implantação para o lote e distribuir o mesmo comando. O serviço tenta vincular a máquina ao iniciar e envia o inventário assim que o vínculo é concluído. Se o Nexus estiver inacessível, o serviço tenta novamente.

Em estações já vinculadas, execute a atualização sem `--servidor` e `--codigo`. Em uma instalação nova sem os parâmetros, clique no ícone da bandeja: a janela do agente abre com a seção **Conexão** pronta para o endereço e o código (sem UAC).

### Por que não há credencial no pacote

A identidade da máquina é uma chave criada **na própria máquina** (no TPM ou
no repositório de chaves de máquina do Windows, não exportável). Copiar a
configuração para outro computador não leva a chave junto.

Imagem do WDS com o agente instalado funciona: em cada máquina gravada, o agente
percebe que o SID e o UUID da placa mudaram, cria uma chave nova e se inscreve
sozinho. Não precisa de nenhum comando antes do sysprep.

### A etapa extra: registrar por script

Se a instalação foi feita sem `--servidor`/`--codigo`, rode o registro com um código de instalação válido:

```cmd
"C:\Program Files\Nexus\Agente\agente.exe" registrar ^
   --servidor http://nexus.empresa.local:4545 ^
   --codigo AAAA-BBBB-CCCC
```

**Códigos de instalação** são gerados em **Administração → Agente Nexus** no
painel, com validade e limite de usos.

| Cenário | Usos | Validade |
|---|---|---|
| Uma máquina | 1 | 1 dia |
| Implantação em lote | número de máquinas + 10% | 7 dias |
| Teste | 1 | 1 dia |

> A máquina não guarda senha: só a própria chave. Use um canal de implantação restrito para distribuir o comando que contém o código.

**Exit code do registro:**

| Código | Significado |
|---|---|
| `0` | registrado |
| `1` | falha grave (sem permissão, servidor inacessível) |
| `3` | **pendente** — aguardando aprovação no Nexus (ou servidor fora do ar); o serviço continua sozinho e começa a coleta assim que for aprovada |

**O código 3 não é erro.** A máquina entra em espera e se registra quando o
servidor estiver acessível ou quando a TI aprovar.

---

## 3. Implantação por GPO

### Passo a passo

A instalação de software da GPO só aceita `.msi`; com o `.exe`, a GPO usa um
**script de inicialização** (roda como SYSTEM, antes do logon).

**1.** Copie o `NexusAgente-Setup-1.2.0.exe` para um compartilhamento de rede acessível
por **SYSTEM** nas estações (permissão de leitura para "Computadores do domínio"):

```
\\servidor\deploy$\NexusAgente-Setup-1.2.0.exe
```

**2.** No GPMC, crie uma GPO e vincule à OU das estações.

**3.** Adicione o script de inicialização:

```
Configuração do Computador → Políticas → Configurações do Windows → Scripts →
Inicialização → Adicionar
```

Conteúdo do `.bat`:

```bat
@echo off
setlocal

set SETUP=\\servidor\deploy$\NexusAgente-Setup-1.2.0.exe
set SERVIDOR=http://nexus.empresa.local:4545
set CODIGO=AAAA-BBBB-CCCC

rem Já tem esta versão? Não faz nada.
for /f "tokens=3" %%v in ('reg query "HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\NexusAgente" /v DisplayVersion 2^>nul') do if "%%v"=="1.2.0" exit /b 0

rem Já vinculada? Só atualiza, sem gastar uso do código.
set VINCULADA=
if exist "%ProgramData%\NexusAgente.Dados\agente.json" set VINCULADA=1
if exist "%ProgramData%\Nexus\agente.json" set VINCULADA=1
if defined VINCULADA (
    "%SETUP%" --quiet
) else (
    "%SETUP%" --quiet --servidor "%SERVIDOR%" --codigo "%CODIGO%"
)
exit /b 0
```

> **As duas verificações são essenciais.** Sem elas, o script reinstala a cada
> reinício e consome usos do código.

### ⚠️ Segurança do código na GPO

O código fica **legível no script da GPO**. Quem tiver acesso ao
compartilhamento pode registrá-lo em outras máquinas.

**Mitigações:**

- validade curta (a janela da implantação, não o mês)
- limite de usos próximo do número real de máquinas
- **revogar o código** em Agente Nexus assim que a implantação terminar
- o código **só registra** — não lê inventário, não altera ativo

---

## 4. Implantação por SCCM / Intune

### SCCM

| Campo | Valor |
|---|---|
| **Tipo** | Script Installer |
| **Programa** | `NexusAgente-Setup-1.2.0.exe --quiet --servidor https://nexus.empresa.local --codigo AAAA-BBBB-CCCC` |
| **Desinstalação** | `NexusAgente-Setup-1.2.0.exe --uninstall --quiet` |
| **Detecção** | Chave de registro `HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\NexusAgente` |
| **Contexto** | Sistema (não usuário) |
| **Códigos de retorno** | `0` sucesso, `3010` reinício suave |

**O contexto "Sistema" é obrigatório** — o instalador cria o serviço e a entrada de logon da bandeja.

### Intune

Empacote como **Win32 app** usando o [IntuneWinAppUtil], com:

```cmd
Instalação:       NexusAgente-Setup-1.2.0.exe --quiet --servidor https://nexus.empresa.local --codigo AAAA-BBBB-CCCC
Desinstalação:    NexusAgente-Setup-1.2.0.exe --uninstall --quiet
Detecção:         chave de registro acima
```

---

## 5. Verificar

```powershell
# 1. o arquivo está no lugar
Test-Path "C:\Program Files\Nexus\Agente\agente.exe"

# 2. o serviço existe e está rodando
Get-Service NexusAgente

# 3. a bandeja abre no logon
Get-ItemProperty "HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Run" -Name NexusAgente

# 4. aparece em Aplicativos e recursos
Get-ItemProperty "HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\NexusAgente" |
    Select-Object DisplayName, DisplayVersion, InstallLocation

# 5. a máquina se registrou? (pasta restrita: rode como administrador)
Test-Path "C:\ProgramData\NexusAgente.Dados\agente.json"
```

**Se o item 5 for `False`**, a configuração (etapa 2) não rodou.

---

## 6. Desinstalar

### Comando

```cmd
NexusAgente-Setup-1.2.0.exe --uninstall --quiet
```

Remove a versão instalada, qualquer que seja. Também funciona por
**Aplicativos instalados**, ou sem o arquivo, pelo Windows Installer:

```cmd
msiexec /x "{GUID do produto}" /qn
```

**O que é removido:**

- arquivo e pasta de instalação
- serviços `NexusAgente`
- entrada de logon da bandeja
- entrada de Aplicativos e recursos
- atalho do Menu Iniciar

**O que NÃO é removido:**

| | Por quê |
|---|---|
| `C:\ProgramData\NexusAgente.Dados\` (configuração) | mantém o vínculo se o agente for reinstalado |
| `C:\ProgramData\Nexus\` (estado e registros) | o instalador não gerencia |

**Para remover também:**

```powershell
Remove-Item "C:\ProgramData\NexusAgente.Dados" -Recurse -Force
Remove-Item "C:\ProgramData\Nexus" -Recurse -Force
Remove-Item "$env:LOCALAPPDATA\Nexus" -Recurse -Force
```

> **O ativo no servidor continua existindo.** Para o servidor parar de aceitar
> a máquina, revogue a máquina em **Administração → Agente Nexus → Máquinas**.

### A senha do agente não bloqueia a desinstalação

A remoção não passa pelo agente — o Windows Installer remove os arquivos
por conta própria.

**Por desenho.** A senha protege a troca de vínculo pela bandeja, não a
remoção (que já exige administrador).

---

## 7. Problemas comuns

### Retorna 1603

Falha genérica. **O log diz o motivo:**

```powershell
Select-String -Path "$env:TEMP\NexusAgente-Setup.log" -Pattern "Error|error"
```

**Causas frequentes:** sem elevação, serviço com o mesmo nome já existente,
arquivo em uso.

### Retorna 1618

Outra instalação em andamento. Aguarde ou reinicie.

### O serviço não inicia

```powershell
Get-EventLog -LogName Application -Source NexusAgente -Newest 10
```

**Causa comum:** agente não configurado. Sem servidor, ele ainda sobe — mas
registra erro no ciclo.

### O ícone não aparece depois de instalar

**É esperado no `--quiet`.** A instalação silenciosa não abre janela na sessão do usuário — quem inicia o
ícone é a entrada `NexusAgente` em `HKLM\Software\Microsoft\Windows\CurrentVersion\Run`,
no próximo logon.

**Saídas:**

- sair e entrar novamente no Windows
- abrir pelo Menu Iniciar → `Nexus Agente`

### "Para trocar o vínculo por aqui, defina a senha do agente"

A máquina já está vinculada e o Nexus não tem senha do agente definida. Defina
em **Administração → Agente Nexus → Senha do agente**, ou troque como
administrador da máquina:

```powershell
& "C:\Program Files\Nexus\Agente\agente.exe" registrar --servidor https://novo-nexus --codigo AAAA-BBBB-CCCC
```

---

## 8. Números

**Com 3.000 máquinas:**

| | |
|---|---|
| Instalações | 3.000 |
| Códigos necessários | 1 de frota (3.500 usos) ou vários por lote |
| Envios/dia (1 h) | 72.000 |
| Requisições/minuto | 50 |
| Pico por estação | ~1 s por máquina |

**O gargalo não é o servidor** — é a distribuição do código de instalação.

---

## 9. Resumo

```mermaid
graph LR
    A[Setup instalado<br/>serviço + bandeja] --> B[Registrar<br/>servidor + código]
    B --> C[Chave própria<br/>da máquina]
    C --> D[Coleta no intervalo<br/>definido no Nexus]
    D --> E[Servidor grava<br/>inventário]
```

**O pacote é igual para todas as máquinas; o vínculo não: cada uma cria a própria
chave e usa o código uma vez.**

---

*Última atualização: versão 1.2.0 do agente.*
