# Gera o instalador oficial do Agente Nexus: NexusAgente-Setup-<versão>.exe,
# a tela de vidro com o MSI dentro (ver installer\Setup.cs).
#
# Uso:  powershell -ExecutionPolicy Bypass -File .\build-setup.ps1 [-Msi <arquivo.msi>] [-Saida <arquivo.exe>]
# O MSI vem de build-msi.ps1 (padrão: dist\NexusAgente-<versão>.msi).
param(
    [string]$Msi,
    [string]$Saida,
    [string]$CertificadoSha1,
    [string]$CertificadoPfx
)

$ErrorActionPreference = 'Stop'
$raiz = $PSScriptRoot
$versao = (Get-Content (Join-Path $raiz 'VERSION') -Raw).Trim()
if (-not $Msi) { $Msi = Join-Path $raiz "dist\NexusAgente-$versao.msi" }
if (-not $Saida) { $Saida = Join-Path $raiz "dist\NexusAgente-Setup-$versao.exe" }
if (-not (Test-Path $Msi)) { throw "MSI não encontrado: $Msi. Rode build-msi.ps1 antes." }

$fw = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319'
$csc = Join-Path $fw 'csc.exe'
$wpf = Join-Path $fw 'WPF'
$icone = Join-Path $raiz 'installer\nexus.ico'
New-Item -ItemType Directory -Force (Split-Path $Saida) | Out-Null

$refs = @(
    'System.dll', 'System.Core.dll', 'System.Xaml.dll', 'System.ServiceProcess.dll',
    (Join-Path $wpf 'WindowsBase.dll'), (Join-Path $wpf 'PresentationCore.dll'), (Join-Path $wpf 'PresentationFramework.dll')
) | ForEach-Object { "/reference:$_" }
$recursos = @(
    "/resource:$Msi,Nexus.msi",
    "/resource:$(Join-Path $raiz 'src\Ui\Tema.xaml'),Nexus.Tema.xaml",
    "/resource:$(Join-Path $raiz 'installer\nexus-256.png'),Nexus.png",
    "/resource:$icone,Nexus.ico"
)
$fontes = @(
    (Join-Path $raiz 'installer\Setup.cs'),
    (Join-Path $raiz 'installer\JanelaSetup.cs'),
    (Join-Path $raiz 'src\Ui\Vidro.cs')
)

& $csc /nologo /target:winexe /platform:anycpu /optimize+ /codepage:65001 "/win32icon:$icone" `
    "/win32manifest:$(Join-Path $raiz 'installer\setup.manifest')" "/out:$Saida" @refs @recursos @fontes
if ($LASTEXITCODE -ne 0) { throw 'Falha ao compilar o instalador.' }

if ($CertificadoSha1 -or $CertificadoPfx) {
    & (Join-Path $raiz 'scripts\assinar.ps1') -Arquivo $Saida -CertificadoSha1 $CertificadoSha1 -CertificadoPfx $CertificadoPfx
}
Write-Host "[ok] $Saida  ($([math]::Round((Get-Item $Saida).Length / 1KB, 1)) KB)"
