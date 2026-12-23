# Assina um arquivo (agente.exe ou o MSI) com Authenticode SHA-256 e carimbo
# de tempo RFC 3161.
#
# ## Por que o carimbo de tempo
#
# Sem ele, a assinatura vale só enquanto o certificado vale: quando ele vence,
# todo agente já instalado passa a parecer "não assinado". Com o carimbo, a
# assinatura continua válida para sempre para o que foi assinado no prazo.
#
# ## Por que Set-AuthenticodeSignature, e não signtool
#
# Já vem no Windows: sem instalar o Windows SDK na máquina de build. Funciona
# para executáveis e para MSI.
#
# Uso (normalmente chamado pelo build.ps1 / build-msi.ps1):
#   .\scripts\assinar.ps1 -Arquivo bin\agente.exe -CertificadoSha1 0123ABCD...
#   .\scripts\assinar.ps1 -Arquivo bin\agente.exe -CertificadoPfx C:\certs\empresa.pfx

param(
    [Parameter(Mandatory = $true)][string]$Arquivo,
    [string]$CertificadoSha1,
    [string]$CertificadoPfx,
    [string]$Carimbo = 'http://timestamp.digicert.com'
)

$ErrorActionPreference = 'Stop'

if ($CertificadoPfx) {
    # Pede a senha do .pfx de forma interativa: ela nunca passa pela linha de
    # comando nem fica no histórico do PowerShell.
    $certificado = Get-PfxCertificate -FilePath $CertificadoPfx
} elseif ($CertificadoSha1) {
    $impressao = ($CertificadoSha1 -replace '\s', '').ToUpperInvariant()
    $certificado = Get-ChildItem Cert:\CurrentUser\My, Cert:\LocalMachine\My |
        Where-Object { $_.Thumbprint -eq $impressao } | Select-Object -First 1
    if (-not $certificado) { throw "Certificado $impressao não encontrado em CurrentUser\My nem LocalMachine\My." }
} else {
    throw 'Informe -CertificadoSha1 ou -CertificadoPfx.'
}

if (-not $certificado.HasPrivateKey) { throw 'O certificado não tem chave privada acessível.' }
$usoCodigo = $certificado.EnhancedKeyUsageList | Where-Object { $_.ObjectId -eq '1.3.6.1.5.5.7.3.3' }
if (-not $usoCodigo) { throw 'O certificado não é de assinatura de código (EKU 1.3.6.1.5.5.7.3.3).' }

$resultado = Set-AuthenticodeSignature -FilePath $Arquivo -Certificate $certificado `
    -HashAlgorithm SHA256 -TimestampServer $Carimbo -IncludeChain NotRoot
if ($resultado.Status -ne 'Valid') {
    throw "Assinatura de $Arquivo falhou: $($resultado.Status) - $($resultado.StatusMessage)"
}
Write-Host "[ok] assinado: $Arquivo ($($certificado.Subject))"
