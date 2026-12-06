# Development installer; deliberately never changes Windows boot/security policy.
[CmdletBinding()]
param([Parameter(Mandatory=$true)]
      [ValidatePattern('^[0-9A-Fa-f]{64}$')][string]$ExpectedCertificateSha256)
$ErrorActionPreference = 'Stop'
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = New-Object Security.Principal.WindowsPrincipal($identity)
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Open Windows PowerShell as administrator (same Windows user) and retry.'
}
if (-not [Environment]::Is64BitOperatingSystem -or [Environment]::OSVersion.Version.Build -lt 22000) {
    throw 'Portall development driver requires Windows 11 x64.'
}
if ($env:PROCESSOR_ARCHITECTURE -ne 'AMD64') {
    throw 'Use native x64 Windows PowerShell; ARM64 is not supported by this package.'
}
$cer = Join-Path $PSScriptRoot 'PortallDevelopment.cer'
$catalog = Join-Path $PSScriptRoot 'PortallVirtualDisplay.cat'
$inf = Join-Path $PSScriptRoot 'PortallVirtualDisplay.inf'
$client = Join-Path $PSScriptRoot 'PortallDisplay.ps1'
$helper = Join-Path $PSScriptRoot 'PortallMonitor.exe'
foreach ($file in @($cer,$catalog,$inf,$client,$helper,(Join-Path $PSScriptRoot 'PortallVirtualDisplay.dll'))) {
    if (-not (Test-Path -LiteralPath $file -PathType Leaf)) { throw "Missing $file" }
}
$hash = (Get-FileHash -LiteralPath $cer -Algorithm SHA256).Hash
if ($hash -ne $ExpectedCertificateSha256) {
    throw 'Certificate SHA256 does not match the independently copied GitHub CI summary.'
}
$cert = New-Object System.Security.Cryptography.X509Certificates.X509Certificate2($cer)
if ($cert.Subject -notlike 'CN=Portall Development CI *' -or $cert.HasPrivateKey -or
    $cert.NotBefore -gt (Get-Date) -or $cert.NotAfter -le (Get-Date)) {
    throw 'Unexpected or expired development certificate.'
}
$eku = @($cert.Extensions | Where-Object { $_.Oid.Value -eq '2.5.29.37' })
if ($eku.Count -ne 1 -or $eku[0].EnhancedKeyUsages.Count -ne 1 -or
    $eku[0].EnhancedKeyUsages[0].Value -ne '1.3.6.1.5.5.7.3.3') {
    throw 'Certificate must be restricted to code signing.'
}
$thumb = $cert.Thumbprint
# Before trusting anything, check that the catalog has a cryptographically
# valid CMS signature made by the exact certificate pinned above.
Add-Type -AssemblyName System.Security
$cms = New-Object System.Security.Cryptography.Pkcs.SignedCms
$cms.Decode([IO.File]::ReadAllBytes($catalog))
$cms.CheckSignature($true)
if ($cms.SignerInfos.Count -ne 1 -or $cms.SignerInfos[0].Certificate.Thumbprint -ne $thumb) {
    throw 'Catalog signer does not match the pinned development certificate.'
}
Write-Host "Certificate: $($cert.Subject)"
Write-Host "SHA256: $hash"
Write-Host "Expires: $($cert.NotAfter)"
Write-Warning 'TEST ONLY: this imports a self-signed code-signing certificate into the machine Root and TrustedPublisher stores. This is system-wide trust, NOT Microsoft certification. Use only a dedicated test PC/VM. No boot/security policy will be changed.'
if ((Read-Host 'Type INSTALLER to explicitly approve this test certificate and driver') -cne 'INSTALLER') {
    Write-Host 'Cancelled. No changes made.'
    return
}
$added = @()
$staged = $false
try {
    foreach ($store in @('Root','TrustedPublisher')) {
        $path = "Cert:\LocalMachine\$store\$thumb"
        if (-not (Test-Path -LiteralPath $path)) {
            Import-Certificate -FilePath $cer -CertStoreLocation "Cert:\LocalMachine\$store" | Out-Null
            $added += $path
        }
    }
    foreach ($file in @($catalog,$client,$helper)) {
        $signature = Get-AuthenticodeSignature -FilePath $file
        if ($signature.Status -ne 'Valid' -or $signature.SignerCertificate.Thumbprint -ne $thumb) {
            throw "Signature validation failed: $file $($signature.Status)"
        }
    }
    # PnPUtil independently validates the complete driver package against the catalog.
    & "$env:SystemRoot\System32\pnputil.exe" /add-driver $inf /install
    if ($LASTEXITCODE -notin @(0,3010)) {
        throw "Windows refused the driver (PnPUtil exit $LASTEXITCODE). Do not alter Secure Boot or signature enforcement."
    }
    $reboot = ($LASTEXITCODE -eq 3010)
    $staged = $true
    Copy-Item -LiteralPath $client,$helper -Destination $HOME -Force
    Write-Host "Driver package accepted by PnPUtil; device activation is not yet verified."
    Write-Host "Client installed in $HOME"
    if ($reboot) { Write-Warning 'Windows requests a reboot before testing.' }
    Write-Host 'Close the administrator console. Launch the client from your normal Windows desktop.'
    Write-Host 'powershell -NoProfile -File "$HOME\PortallDisplay.ps1" -Server 192.168.1.30 -Extend'
    Write-Host "Test certificate thumbprint for later cleanup: $thumb"
} catch {
    if (-not $staged) {
        foreach ($path in $added) { Remove-Item -LiteralPath $path -ErrorAction Continue }
    } else {
        Write-Warning 'Driver staging succeeded, but client setup failed; the certificate remains for the staged driver.'
    }
    throw
}
