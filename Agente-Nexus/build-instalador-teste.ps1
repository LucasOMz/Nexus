# Gera o instalador de TESTE do Agente Nexus: um único .exe, sem serviço,
# instalado só para o usuário (ver installer\InstaladorTeste.cs).
#
# Uso:  powershell -ExecutionPolicy Bypass -File .\build-instalador-teste.ps1 [-Saida <arquivo.exe>]
# Padrão: Downloads\installer_nexus.exe. Para o parque, use o MSI (build-msi.ps1).
param(
    [string]$Saida = (Join-Path ([Environment]::GetFolderPath('UserProfile')) 'Downloads\installer_nexus.exe')
)

$ErrorActionPreference = 'Stop'
$raiz = $PSScriptRoot
& (Join-Path $raiz 'build.ps1') -SomenteAgente
$fw = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319'
$csc = Join-Path $fw 'csc.exe'
$wpf = Join-Path $fw 'WPF'
$agente = Join-Path $raiz 'bin\agente.exe'
$icone = Join-Path $raiz 'installer\nexus.ico'
New-Item -ItemType Directory -Force (Split-Path $Saida) | Out-Null

# Visual de vidro (WPF) compartilhado com a janela do agente: src\Ui.
$refs = @(
    'System.dll', 'System.Core.dll', 'System.Xaml.dll',
    (Join-Path $wpf 'WindowsBase.dll'), (Join-Path $wpf 'PresentationCore.dll'), (Join-Path $wpf 'PresentationFramework.dll')
) | ForEach-Object { "/reference:$_" }
$recursos = @(
    "/resource:$agente,Nexus.payload",
    "/resource:$(Join-Path $raiz 'src\Ui\Tema.xaml'),Nexus.Tema.xaml",
    "/resource:$(Join-Path $raiz 'installer\nexus-256.png'),Nexus.png",
    "/resource:$icone,Nexus.ico"
)
$fontes = @((Join-Path $raiz 'installer\InstaladorTeste.cs'), (Join-Path $raiz 'installer\JanelaSetup.cs'), (Join-Path $raiz 'src\Ui\Vidro.cs'))

& $csc /nologo /target:winexe /platform:anycpu /optimize+ /codepage:65001 "/win32icon:$icone" "/out:$Saida" @refs @recursos @fontes
if ($LASTEXITCODE -ne 0) { throw 'Falha ao compilar o instalador de teste.' }
Write-Host "[ok] $Saida  ($([math]::Round((Get-Item $Saida).Length / 1KB, 1)) KB)"
