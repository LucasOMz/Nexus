# Compila o Agente Nexus — sem SDK.
#
# ## Por que não MSBuild / dotnet
#
# O alvo é Windows 10 e 11 de parque corporativo. O compilador que **já
# existe** em qualquer instalação é o `csc.exe` do Framework 4.0 — em
# `%WINDIR%\Microsoft.NET\Framework64\v4.0.30319`. Sem SDK, sem NuGet, sem
# Runtime adicional para distribuir.
#
# A limitação: é **C# 5**. Sem interpolação de string, sem membros de
# expressão, sem `nameof`.
#
# ## Saída
#
#   bin\agente.exe   UM binário para todos os modos:
#                      (sem argumento) bandeja
#                      --servico       serviço
#                      coletar / registrar / enviar
#
# A distribuição é o MSI (build-msi.ps1), que chama este script. O antigo
# setup.exe autoextraível foi removido: um executável que carrega outro
# executável e scripts PowerShell embutidos e os grava em disco é exatamente
# o padrão de "dropper" que o Defender pune — e o MSI já faz tudo isso de
# forma transparente e auditável.
#
# ## Se o Windows bloquear o script
#
#   powershell -ExecutionPolicy Bypass -File .\build.ps1

param(
    # -SomenteAgente: mantido por compatibilidade (o MSI o usa); hoje a build já
    # produz só o agente.
    [switch]$Rodar, [switch]$SomenteAgente,
    [string]$CertificadoSha1, [string]$CertificadoPfx
)

$ErrorActionPreference = "Stop"
$raiz = Split-Path -Parent $MyInvocation.MyCommand.Path
& python (Join-Path $raiz 'scripts\sync-version.py') --check
if ($LASTEXITCODE -ne 0) { throw 'Versões divergentes; execute scripts/sync-version.py.' }
$src = Join-Path $raiz "src"

$csc = Join-Path $env:WINDIR "Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if (-not (Test-Path $csc)) {
    $csc = Join-Path $env:WINDIR "Microsoft.NET\Framework\v4.0.30319\csc.exe"
}
if (-not (Test-Path $csc)) {
    throw "csc.exe nao encontrado. Este script exige o .NET Framework 4.0 ou superior."
}

$bin = Join-Path $raiz "bin"
$dist = Join-Path $raiz "dist"
foreach ($pasta in @($bin, $dist)) {
    if (-not (Test-Path $pasta)) { New-Item -ItemType Directory -Path $pasta | Out-Null }
}

$fontes = @(
    (Join-Path $src "Program.cs"),
    (Join-Path $src "Configuracao.cs"),
    (Join-Path $src "Identidade.cs"),
    (Join-Path $src "DadosProtegidos.cs"),
    (Join-Path $src "CanalLocal.cs"),
    (Join-Path $src "Servico.cs"),
    (Join-Path $src "Bandeja.cs"),
    (Join-Path $src "ConsoleSobDemanda.cs"),
    (Join-Path $src "Tema.cs"),
    (Join-Path $src "Privilegio.cs"),
    (Join-Path $src "ColetorSoftware.cs"),
    (Join-Path $src "Ui\Vidro.cs")
)
foreach ($f in $fontes) {
    if (-not (Test-Path $f)) { throw "Fonte ausente: $f" }
}

# =====================================================================
# 1. Agente — um binário, todos os modos
# =====================================================================
$exeAgente = Join-Path $bin "agente.exe"
# Janelas em WPF (Ui\Vidro.cs + Ui\Tema.xaml): vem com o próprio .NET Framework 4.x.
$wpf = Join-Path (Split-Path $csc) "WPF"
# Icone embutido no .exe: e o que o Windows mostra ao procurar o arquivo, e
# o que aparece na barra de tarefas.
$icone = Join-Path $raiz "installer\nexus.ico"
$marca = Join-Path $raiz "installer\nexus-256.png"
# A bandeja inicia na sessão do usuário. Ações administrativas pedem elevação sob demanda.
$manifesto = Join-Path $src "agente.manifest"

& $csc /nologo /target:winexe /main:AgenteNexus.Programa "/win32icon:$icone" "/resource:$icone,Nexus.ico" "/resource:$marca,Nexus.png" "/resource:$(Join-Path $src 'Ui\Tema.xaml'),Nexus.Tema.xaml" "/win32manifest:$manifesto" "/out:$exeAgente" /platform:anycpu /optimize+ `
    /reference:System.dll `
    /reference:System.Core.dll `
    /reference:System.Management.dll `
    /reference:System.Web.Extensions.dll `
    /reference:System.Security.dll `
    /reference:System.ServiceProcess.dll `
    /reference:System.Windows.Forms.dll `
    /reference:System.Drawing.dll `
    /reference:System.Xaml.dll `
    "/reference:$wpf\WindowsBase.dll" `
    "/reference:$wpf\PresentationCore.dll" `
    "/reference:$wpf\PresentationFramework.dll" `
    $fontes
if ($LASTEXITCODE -ne 0) { throw "Falha ao compilar o agente (codigo $LASTEXITCODE)." }
Write-Host "[ok] $exeAgente  ($([math]::Round((Get-Item $exeAgente).Length / 1KB, 1)) KB)"

# =====================================================================
# 2. Assinatura Authenticode (opcional, recomendada)
# =====================================================================
#
# Binário assinado é o fator que mais pesa na reputação do SmartScreen e do
# Defender. Informe o certificado de assinatura de código da empresa por
# impressão digital (no repositório de certificados do usuário ou da máquina)
# ou por arquivo .pfx. Sem certificado, a build segue sem assinar.
#
#   .\build.ps1 -CertificadoSha1 0123ABCD...
#   .\build.ps1 -CertificadoPfx C:\certs\empresa.pfx   (pede a senha)
if ($CertificadoSha1 -or $CertificadoPfx) {
    & (Join-Path $raiz 'scripts\assinar.ps1') -Arquivo $exeAgente -CertificadoSha1 $CertificadoSha1 -CertificadoPfx $CertificadoPfx
} else {
    Write-Host "[aviso] agente.exe NAO assinado. Veja docs\antivirus-e-assinatura.md."
}

if ($Rodar) {
    Write-Host ""
    & $exeAgente coletar
}
