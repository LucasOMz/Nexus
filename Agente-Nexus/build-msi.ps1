param(
    [string]$WixBin = (Join-Path $PSScriptRoot 'tools\wix'),
    [switch]$SemValidacaoIce,
    # Certificado de assinatura de código (ver docs\antivirus-e-assinatura.md).
    # Assina o agente.exe e o MSI. Sem certificado, gera sem assinar.
    [string]$CertificadoSha1, [string]$CertificadoPfx
)

$ErrorActionPreference = 'Stop'
$wixBin = (Resolve-Path $WixBin).Path
$raiz = $PSScriptRoot
& python (Join-Path $raiz 'scripts\sync-version.py') --check
if ($LASTEXITCODE -ne 0) { throw 'Versões divergentes; execute scripts/sync-version.py.' }
$versao = ([xml](Get-Content -Raw (Join-Path $raiz 'installer\nexus.wxs'))).Wix.Product.Version
Push-Location $raiz
try {
    & .\build.ps1 -SomenteAgente -CertificadoSha1 $CertificadoSha1 -CertificadoPfx $CertificadoPfx
    New-Item -ItemType Directory -Path 'installer\obj' -Force | Out-Null
    $csc = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
    & $csc /nologo /target:winexe /platform:x64 /optimize+ /reference:System.Management.dll /out:installer\obj\FecharBandeja.exe installer\FecharBandeja.cs
    if ($LASTEXITCODE -ne 0) { throw 'Falha ao compilar o auxiliar de atualização da bandeja.' }

    & (Join-Path $wixBin 'candle.exe') -nologo -arch x64 "-dAgentVersion=$versao" '-dAgenteExe=bin\agente.exe' '-dIcone=installer\nexus.ico' -out 'installer\obj\nexus.wixobj' 'installer\nexus.wxs'
    if ($LASTEXITCODE -ne 0) { throw "candle.exe retornou $LASTEXITCODE." }

    $saida = "dist\NexusAgente-$versao.msi"
    $validacao = @()
    if ($SemValidacaoIce) { $validacao += '-sval' }
    & (Join-Path $wixBin 'light.exe') @validacao -nologo -ext WixUIExtension -ext WixUtilExtension -cultures:pt-BR -out $saida 'installer\obj\nexus.wixobj'
    if ($LASTEXITCODE -ne 0) { throw "light.exe retornou $LASTEXITCODE." }
    if ($CertificadoSha1 -or $CertificadoPfx) {
        & (Join-Path $raiz 'scripts\assinar.ps1') -Arquivo (Join-Path $raiz $saida) -CertificadoSha1 $CertificadoSha1 -CertificadoPfx $CertificadoPfx
    }
    Write-Host (Join-Path $raiz $saida)
} finally {
    Pop-Location
}
