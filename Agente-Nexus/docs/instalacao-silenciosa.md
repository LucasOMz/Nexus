# Instalação silenciosa do Agente Nexus

Como instalar, configurar e remover o agente em massa, sem interação.

## Pacote atual: MSI 1.1.0

Execute em uma sessão elevada ou pela conta SYSTEM. Para instalar e conectar automaticamente:

```cmd
msiexec.exe /i "NexusAgente-1.1.0.msi" /qn /norestart SERVER="http://192.168.7.19:4545" CODIGO="SEU-CODIGO-DE-INSTALACAO" /L*v "nexus-agente-instalacao.log"
```

`SERVER` é o endereço base do Nexus, sem `/#/home`. `CODIGO` é o código de instalação gerado em **Administração → Sistema → Agente Nexus**, não o token permanente da máquina. Informe ambos juntos.

Para atualizar um MSI já vinculado, execute o mesmo comando sem `SERVER` e `CODIGO`. Os instaladores EXE antigos foram substituídos pelo MSI. O serviço faz o vínculo e o primeiro envio em segundo plano.

---

## Antes de começar

| Item | |
|---|---|
| **Pacote** | `dist\NexusAgente-1.1.0.msi` |
| **Requisitos** | Windows 10 ou 11, .NET Framework 4.0+, administrador |
| **Servidor** | Nexus 3.70.0 ou superior |

Execute o instalador com uma conta administradora ou por SYSTEM. A bandeja abre na sessão do usuário.

---

## 1. Instalar

### Comando básico

```cmd
msiexec /i "NexusAgente-1.1.0.msi" /qn SERVER="http://192.168.7.19:4545" CODIGO="SEU-CODIGO-DE-INSTALACAO"
```

### Com log (recomendado para diagnóstico)

```cmd
msiexec /i "NexusAgente-1.1.0.msi" /qn SERVER="http://192.168.7.19:4545" CODIGO="SEU-CODIGO-DE-INSTALACAO" /l*v "%TEMP%\nexus-instalacao.log"
```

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

### Opções úteis do msiexec

| Parâmetro | Efeito |
|---|---|
| `/qn` | sem interface |
| `/qb` | barra de progresso básica |
| `/l*v arquivo.log` | log detalhado |
| `/norestart` | não reiniciar |
| `REBOOT=ReallySuppress` | impede reinício em qualquer caso |

## 2. Configurar no próprio MSI

```cmd
msiexec /i NexusAgente-1.1.0.msi /qn /norestart SERVER="https://nexus.empresa.local" CODIGO="AAAA-BBBB-CCCC"
```

Gere o código em **Administração → Sistema → Agente Nexus**. Você pode usar um código de implantação para o lote e distribuir o mesmo comando. O serviço tenta vincular a máquina ao iniciar e envia o inventário assim que o vínculo é concluído. Se o Nexus estiver inacessível, o serviço tenta novamente.

Em estações já vinculadas, execute a atualização sem `SERVER` e `CODIGO`. Em uma instalação nova sem os parâmetros, clique no ícone da bandeja: a janela do agente abre com a seção **Conexão** pronta para o endereço e o código (sem UAC).

### Por que não dá para colocar o token no pacote

O token da máquina é cifrado com **DPAPI de escopo de máquina**. Ele só é
decifrável **na própria máquina** que o gerou — preparar o arquivo de
configuração em outro computador e copiar não funciona.

**Cada máquina precisa executar o registro uma vez**, porque é ela que recebe
e cifra o seu token.

### A etapa extra: registrar por script

Depois do `msiexec`, rode o registro com um código de instalação válido:

```cmd
"C:\Program Files\Nexus\Agente\agente.exe" registrar ^
   --servidor http://192.168.7.19:4545 ^
   --codigo AAAA-BBBB-CCCC
```

**Códigos de instalação** são gerados em **Administração → Agente Nexus** no
painel, com validade e limite de usos.

| Cenário | Usos | Validade |
|---|---|---|
| Uma máquina | 1 | 1 dia |
| Implantação em lote | número de máquinas + 10% | 7 dias |
| Teste | 1 | 1 dia |

> O código e o token da estação ficam cifrados na própria máquina. Use um canal de implantação restrito para distribuir o comando que contém o código.

**Exit code do registro:**

| Código | Significado |
|---|---|
| `0` | registrado |
| `1` | falha grave (sem permissão, servidor inacessível) |
| `3` | **pendente** — código guardado, o serviço tenta de novo sozinho |

**O código 3 não é erro.** A máquina entra em espera e se registra quando o
servidor estiver acessível ou quando o ativo existir.

---

## 3. Implantação por GPO

### Passo a passo

**1.** Copie o `NexusAgente-1.1.0.msi` para um compartilhamento de rede acessível
por **SYSTEM** nas estações:

```
\\servidor\deploy$\NexusAgente-1.1.0.msi
```

**2.** No GPMC, crie uma GPO e vincule ao OU das estações.

**3.** `Configuração do Computador → Políticas → Configurações de Software →
Instalação de Software → Novo → Pacote`

**4.** Escolha **Avançado** e marque **"Ignorar linguagem"** se o pacote
reclamar de idioma.

**5.** Em **Implantação**, escolha **Atribuído**.

**Isso instala o serviço.** A configuração (servidor + código) precisa da
etapa 2 — um **script de inicialização** na mesma GPO:

```
Configuração do Computador → Políticas → Configurações do Windows → Scripts →
Inicialização → Adicionar
```

Conteúdo do `.bat`:

```bat
@echo off
setlocal

set AGENTE=C:\Program Files\Nexus\Agente\agente.exe
set SERVIDOR=http://192.168.7.19:4545
set CODIGO=AAAA-BBBB-CCCC

rem Já configurado? Não faz nada.
if exist "%ProgramData%\Nexus\agente.json" exit /b 0

"%AGENTE%" registrar --servidor "%SERVIDOR%" --codigo "%CODIGO%"
exit /b 0
```

> **O `if exist` é essencial.** Sem ele, o script reconfigura a máquina a cada
> reinício, consumindo usos do código e criando tokens órfãos.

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
| **Tipo** | Windows Installer (`*.msi`) |
| **Programa** | `msiexec /i "NexusAgente-1.1.0.msi" /qn` |
| **Detecção** | Chave de registro `HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\NexusAgente` |
| **Contexto** | Sistema (não usuário) |

**O contexto "Sistema" é obrigatório** — o MSI cria serviço e a entrada de logon da bandeja.

### Intune

Empacote como **Win32 app** usando o [IntuneWinAppUtil], com:

```cmd
Instalação:       msiexec /i "NexusAgente-1.1.0.msi" /qn
Desinstalação:    msiexec /x "{GUID do produto}" /qn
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
msiexec /x NexusAgente-1.1.0.msi /qn
```

**Ou pelo GUID do produto** (não precisa do arquivo):

```cmd
msiexec /x "{GUID}" /qn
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
| `C:\ProgramData\Nexus\` (configuração e token) | o MSI não gerencia — o caminho tem `Permanent="yes"` |

**Para remover também:**

```powershell
Remove-Item "C:\ProgramData\Nexus" -Recurse -Force
Remove-Item "$env:LOCALAPPDATA\Nexus" -Recurse -Force
```

> **O ativo no servidor continua existindo.** Para o servidor parar de aceitar
> a máquina, revogue o token em **Administração → Agente Nexus**.

### A senha do agente não bloqueia a desinstalação

O `msiexec /x` não passa pelo agente — o Windows Installer remove os arquivos
por conta própria.

**Por desenho.** A senha protege a troca de vínculo pela bandeja, não a
remoção (que já exige administrador).

---

## 7. Problemas comuns

### `msiexec` retorna 1603

Falha genérica. **O log diz o motivo:**

```powershell
Select-String -Path "$env:TEMP\nexus-instalacao.log" -Pattern "Error|error"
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

**É esperado.** O MSI não abre janela na sessão do usuário — quem inicia o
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
    A[MSI instalado<br/>serviço + bandeja] --> B[Registrar<br/>servidor + código]
    B --> C[Token cifrado<br/>na máquina]
    C --> D[Coleta no intervalo<br/>definido no Nexus]
    D --> E[Servidor grava<br/>inventário]
```

**O MSI faz metade. A outra metade é o `registrar` — e não há como embutir,
porque o token nasce por máquina.**

---

*Última atualização: versão 1.1.0 do agente.*
