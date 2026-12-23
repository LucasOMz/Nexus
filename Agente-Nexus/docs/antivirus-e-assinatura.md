# Agente Nexus, Microsoft Defender e assinatura de código

Por que um agente de inventário legítimo pode ser marcado como "Trojan", o que
o código já faz para evitar isso e o que só a empresa pode fazer.

---

## 1. Por que acontece

O Defender não acusa "coletar dados" por si só: o Gerenciador de Tarefas e o
`msinfo32` também coletam. Ele soma **sinais**, e cada um isolado é inofensivo:

| Sinal | Por que pesa |
|---|---|
| Binário **sem assinatura** e com pouca reputação | o principal; ninguém "conhece" o arquivo |
| Executável que **carrega outro executável e scripts** e os grava em disco | padrão de *dropper* |
| Uso de `WTSQueryUserToken` / `DuplicateTokenEx` / `CreateProcessAsUser` | padrão de escalada e movimentação lateral |
| Processo que **se relança elevado** sozinho | padrão de contorno de UAC |
| WMI amplo + envio HTTP para endereço interno | padrão de *infostealer* quando somado aos anteriores |
| Metadados vazios (sem empresa, descrição, versão) | binário "descartável" |
| PowerShell com `-ExecutionPolicy Bypass` | padrão de *loader* |

---

## 2. O que o código já faz (versão atual)

| Medida | Onde |
|---|---|
| **Removido** o `setup.exe` autoextraível (exe + PS1 embutidos). Distribuição só por **MSI** | `build.ps1`, `src/Instalador.cs` (apagado) |
| **Removido** o código morto de manipulação de token de sessão | `src/BandejaNaSessao.cs` (apagado) |
| **Sem auto-elevação para configurar.** A bandeja pede ao serviço por named pipe local; só "Iniciar serviço" usa o UAC padrão | `src/CanalLocal.cs`, `src/Privilegio.cs` |
| Metadados completos: título, descrição, empresa, produto, versão | `src/Program.cs` |
| Manifesto `asInvoker`, compatível com Windows 10/11, DPI | `src/agente.manifest` |
| Caminho fixo em `Program Files`, serviço com nome e descrição honestos | `installer/nexus.wxs` |
| Nenhum PowerShell, script ou download em tempo de execução | — |
| Nenhuma porta de escuta na rede; ações remotas de lista fechada | `src/Servico.cs` |
| Nada de navegador, documentos, teclado ou tela do usuário | `src/Program.cs` (cabeçalho) |
| Assinatura Authenticode SHA-256 com carimbo de tempo **pronta na build** | `scripts/assinar.ps1` |

---

## 3. O que depende da empresa (em ordem de impacto)

### 3.1 Assinar o agente e o MSI — o mais importante

Compre um certificado de **assinatura de código** (OV ou EV) em uma AC
reconhecida, em nome da empresa. EV ganha reputação no SmartScreen mais
rápido; OV funciona após algumas semanas de uso.

Com o certificado instalado no repositório do usuário (ou um `.pfx`):

```powershell
.\build-msi.ps1 -CertificadoSha1 0123456789ABCDEF0123456789ABCDEF01234567
# ou
.\build-msi.ps1 -CertificadoPfx C:\certs\empresa.pfx    # pede a senha
```

O build assina o `agente.exe` **antes** de empacotar e depois o MSI. Confira:

```powershell
Get-AuthenticodeSignature "C:\Program Files\Nexus\Agente\agente.exe" | Format-List Status, SignerCertificate
```

Depois de assinar, troque `AssemblyCompany`/`AssemblyCopyright` em
`src/Program.cs` e `Manufacturer` em `installer/nexus.wxs` pelo nome jurídico
que está no certificado: os três devem bater.

### 3.2 Enviar como falso positivo à Microsoft

Se uma versão já assinada ainda for detectada:
<https://www.microsoft.com/wdsi/filesubmission>, escolha **Software
developer**, envie o `agente.exe` e o MSI e descreva: "agente de inventário de
TI interno, distribuído por MSI, coleta hardware via WMI". A análise costuma
levar de 1 a 3 dias úteis, e vale para a assinatura (hash) enviada.

Reenvie a cada versão nova até o certificado ter reputação própria.

### 3.3 Liberar na política corporativa (se houver Intune/Defender for Endpoint)

Prefira **indicador de certificado** (permitir o que for assinado pelo
certificado da empresa) a exclusão por pasta: exclusão por caminho abre uma
brecha para qualquer arquivo colocado ali.

---

## 4. O que NÃO fazer

- Ofuscar, compactar (UPX) ou criptografar o executável: piora a detecção.
- Distribuir por `.ps1` com `-ExecutionPolicy Bypass` ou por `setup.exe` caseiro.
- Pedir aos usuários que desliguem o Defender ou adicionem exclusões manuais.
- Baixar módulos ou atualizações pelo próprio agente em tempo de execução.
