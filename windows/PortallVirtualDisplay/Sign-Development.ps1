# Run only on a disposable CI build machine. Never export the private key.
[CmdletBinding()]
param([string]$Source = (Join-Path $PSScriptRoot 'package'),
      [string]$Destination = (Join-Path $PSScriptRoot 'package-test-signed'))
$ErrorActionPreference = 'Stop'
if (Test-Path -LiteralPath $Destination) { throw 'Signing destination already exists' }
New-Item -ItemType Directory -Path $Destination | Out-Null
Copy-Item -Path (Join-Path $Source '*') -Destination $Destination
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'Install-Portall.ps1') -Destination $Destination
$catalog = Join-Path $Destination 'PortallVirtualDisplay.cat'
$inf = Join-Path $Destination 'PortallVirtualDisplay.inf'
$dll = Join-Path $Destination 'PortallVirtualDisplay.dll'
$client = Join-Path $Destination 'PortallDisplay.ps1'
$helper = Join-Path $Destination 'PortallMonitor.exe'
$installer = Join-Path $Destination 'Install-Portall.ps1'
foreach ($file in @($catalog,$inf,$dll,$client,$helper,$installer)) {
    if (-not (Test-Path -LiteralPath $file -PathType Leaf)) { throw "Missing $file" }
}
$sdk = Join-Path $PSScriptRoot 'packages\Microsoft.Windows.SDK.CPP.10.0.28000.3231'
$signTool = Get-ChildItem -LiteralPath $sdk -Recurse -Filter signtool.exe -File |
    Where-Object { $_.DirectoryName -match '\\x64(\\|$)' } | Select-Object -First 1
if (-not $signTool) {
    $signTool = Get-ChildItem -Path (Join-Path ${env:ProgramFiles(x86)} 'Windows Kits\10\bin\*\x64\signtool.exe') -File |
        Sort-Object FullName -Descending | Select-Object -First 1
}
if (-not $signTool) { throw 'Native signtool.exe not found' }
$cert = New-SelfSignedCertificate -Type CodeSigningCert `
    -Subject "CN=Portall Development CI $env:GITHUB_RUN_ID" `
    -CertStoreLocation 'Cert:\CurrentUser\My' -KeyAlgorithm RSA -KeyLength 3072 `
    -KeyExportPolicy NonExportable -HashAlgorithm SHA256 -NotAfter (Get-Date).AddDays(30)
$thumb = $cert.Thumbprint
$cer = Join-Path $Destination 'PortallDevelopment.cer'
try {
    Export-Certificate -Cert $cert -FilePath $cer -Type CERT | Out-Null
    # Trust is limited to this disposable CI runner, and is removed in finally.
    foreach ($store in @('Root','TrustedPublisher')) {
        Import-Certificate -FilePath $cer -CertStoreLocation "Cert:\LocalMachine\$store" | Out-Null
    }
    # Preserve the already-generated catalog's INF/DLL hashes: do NOT modify the DLL.
    foreach ($file in @($catalog,$helper)) {
        & $signTool.FullName sign /fd SHA256 /s My /sha1 $thumb /v $file
        if ($LASTEXITCODE -ne 0) { throw "SignTool signing failed: $file" }
    }
    foreach ($file in @($client,$installer)) {
        $signature = Set-AuthenticodeSignature -FilePath $file -Certificate $cert -HashAlgorithm SHA256
        if ($signature.Status -ne 'Valid') { throw "Script signature failed: $file $($signature.Status)" }
    }
    foreach ($file in @($catalog,$client,$helper,$installer)) {
        $signature = Get-AuthenticodeSignature -FilePath $file
        if ($signature.Status -ne 'Valid' -or $signature.SignerCertificate.Thumbprint -ne $thumb) {
            throw "Unexpected signature: $file $($signature.Status)"
        }
    }
    foreach ($file in @($inf,$dll)) {
        & $signTool.FullName verify /pa /v /c $catalog $file
        if ($LASTEXITCODE -ne 0) { throw "Catalog membership verification failed: $file" }
    }
    $hash = (Get-FileHash -LiteralPath $cer -Algorithm SHA256).Hash
    Write-Host "Portall development certificate SHA256: $hash"
    if ($env:GITHUB_STEP_SUMMARY) {
        @(
            '### Portall development signing (NOT Microsoft-certified)'
            ''
            "Certificate SHA256: **$hash**"
            ''
            "Expires UTC: $($cert.NotAfter.ToUniversalTime().ToString('u'))"
            ''
            'Catalog membership and Authenticode of installer, client and helper verified on CI. Installation/loading on a physical Windows PC is not verified.'
            'Download the TEST-SIGNED artifact from this run only. Never disable Secure Boot, HVCI or driver signature enforcement.'
        ) | Out-File -LiteralPath $env:GITHUB_STEP_SUMMARY -Append -Encoding utf8
    }
    Write-Host 'Development signatures verified. No private key exported.'
} finally {
    foreach ($store in @('Root','TrustedPublisher')) {
        $path = "Cert:\LocalMachine\$store\$thumb"
        if (Test-Path -LiteralPath $path) { Remove-Item -LiteralPath $path -ErrorAction Continue }
    }
    $path = "Cert:\CurrentUser\My\$thumb"
    if (Test-Path -LiteralPath $path) { Remove-Item -LiteralPath $path -DeleteKey -ErrorAction Continue }
}
