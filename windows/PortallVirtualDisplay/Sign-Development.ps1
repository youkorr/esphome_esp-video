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
$app = Join-Path $Destination 'PortallDisplay.exe'
$gpu = Join-Path $Destination 'PortallCapture.dll'
foreach ($file in @($catalog,$inf,$dll,$client,$helper,$installer,$app,$gpu)) {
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
    foreach ($file in @($catalog,$helper,$app,$gpu)) {
        & $signTool.FullName sign /fd SHA256 /s My /sha1 $thumb /v $file
        if ($LASTEXITCODE -ne 0) { throw "SignTool signing failed: $file" }
    }
    foreach ($file in @($client,$installer)) {
        $signature = Set-AuthenticodeSignature -FilePath $file -Certificate $cert -HashAlgorithm SHA256
        if ($signature.Status -ne 'Valid') { throw "Script signature failed: $file $($signature.Status)" }
    }
    foreach ($file in @($catalog,$client,$helper,$installer,$app,$gpu)) {
        $signature = Get-AuthenticodeSignature -FilePath $file
        if ($signature.Status -ne 'Valid' -or $signature.SignerCertificate.Thumbprint -ne $thumb) {
            throw "Unexpected signature: $file $($signature.Status)"
        }
    }
    foreach ($file in @($inf,$dll)) {
        & $signTool.FullName verify /pa /v /c $catalog $file
        if ($LASTEXITCODE -ne 0) { throw "Catalog membership verification failed: $file" }
    }
    # Build a self-contained GUI installer from the exact signed payload.
    $csc = Join-Path $env:SystemRoot 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
    $resources = @()
    foreach ($name in @('PortallDevelopment.cer','PortallVirtualDisplay.cat','PortallVirtualDisplay.inf','PortallVirtualDisplay.dll','PortallMonitor.exe','PortallDisplay.exe','PortallCapture.dll','LICENSE-MS-PL.txt',
                        'Microsoft.Web.WebView2.Core.dll','Microsoft.Web.WebView2.WinForms.dll','WebView2Loader.dll','LICENSE-WebView2.txt')) {
        $path = Join-Path $Destination $name
        $digest = (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash
        $hashfile = "$path.sha256"
        [IO.File]::WriteAllText($hashfile,$digest,[Text.Encoding]::ASCII)
        $resources += "/resource:$path,$name"
        $resources += "/resource:$hashfile,$name.sha256"
    }
    $setupDir = Join-Path $PSScriptRoot 'setup'
    New-Item -ItemType Directory -Path $setupDir | Out-Null
    $setup = Join-Path $setupDir 'PortallSetup.exe'
    & $csc /nologo /target:winexe /platform:x64 /optimize+ "/out:$setup" /win32manifest:Setup.manifest /win32icon:Portall.ico /reference:System.dll /reference:System.Core.dll /reference:System.Security.dll /reference:System.Windows.Forms.dll /reference:System.Drawing.dll @resources PortallSetup.cs SetupWizard.cs
    if ($LASTEXITCODE -ne 0) { throw 'Setup build failed' }
    & $signTool.FullName sign /fd SHA256 /s My /sha1 $thumb /v $setup
    if ($LASTEXITCODE -ne 0) { throw 'Setup signing failed' }
    $setupSig = Get-AuthenticodeSignature -FilePath $setup
    if ($setupSig.Status -ne 'Valid' -or $setupSig.SignerCertificate.Thumbprint -ne $thumb) { throw 'Setup signature invalid' }
    $test = Start-Process $setup -ArgumentList '--self-test' -Wait -PassThru
    if ($test.ExitCode -ne 0) { throw 'Setup payload self-test failed' }
    Get-ChildItem -LiteralPath $Destination -Filter '*.sha256' | Remove-Item
    $setupHash = (Get-FileHash -LiteralPath $setup -Algorithm SHA256).Hash
    [IO.File]::WriteAllText((Join-Path $setupDir 'PortallSetup.exe.sha256'), "$setupHash  PortallSetup.exe" + [Environment]::NewLine, [Text.Encoding]::ASCII)
    Write-Host "PortallSetup.exe SHA256: $setupHash"
    if ($env:GITHUB_STEP_SUMMARY) { "PortallSetup.exe SHA256: **$setupHash**" | Out-File -LiteralPath $env:GITHUB_STEP_SUMMARY -Append -Encoding utf8 }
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
    # The optional kernel-mode audio driver, signed with the same certificate so
    # the trust PortallSetup.exe installs covers it. Unlike the user-mode display
    # driver, Windows loads it only on a PC started in test mode.
    $audioSource = Join-Path $PSScriptRoot 'audio-package'
    if (Test-Path -LiteralPath $audioSource) {
        $audioDestination = Join-Path $PSScriptRoot 'audio-package-test-signed'
        New-Item -ItemType Directory -Path $audioDestination | Out-Null
        Copy-Item -Path (Join-Path $audioSource '*') -Destination $audioDestination
        Copy-Item -LiteralPath $cer -Destination $audioDestination
        Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'Install-PortallAudio.ps1') -Destination $audioDestination
        $sys = Join-Path $audioDestination 'PortallAudio.sys'
        $audioCatalog = Join-Path $audioDestination 'PortallAudio.cat'
        $audioInf = Join-Path $audioDestination 'PortallAudio.inf'
        $audioScript = Join-Path $audioDestination 'Install-PortallAudio.ps1'
        foreach ($file in @($sys,$audioCatalog,$audioInf,$audioScript)) {
            if (-not (Test-Path -LiteralPath $file -PathType Leaf)) { throw "Missing $file" }
        }
        # The install script only ever runs on the user's PC: parse it here so a
        # syntax error fails this build instead of reaching them.
        $parseErrors = $null
        [void][System.Management.Automation.Language.Parser]::ParseFile($audioScript, [ref]$null, [ref]$parseErrors)
        if ($parseErrors) { throw "Install-PortallAudio.ps1 does not parse: $($parseErrors[0])" }
        # An embedded signature leaves the PE image hash the catalog holds unchanged.
        foreach ($file in @($sys,$audioCatalog)) {
            & $signTool.FullName sign /fd SHA256 /s My /sha1 $thumb /v $file
            if ($LASTEXITCODE -ne 0) { throw "SignTool signing failed: $file" }
        }
        $signature = Set-AuthenticodeSignature -FilePath $audioScript -Certificate $cert -HashAlgorithm SHA256
        if ($signature.Status -ne 'Valid') { throw "Script signature failed: $audioScript $($signature.Status)" }
        foreach ($file in @($audioInf,$sys)) {
            & $signTool.FullName verify /pa /v /c $audioCatalog $file
            if ($LASTEXITCODE -ne 0) { throw "Catalog membership verification failed: $file" }
        }
        & $signTool.FullName verify /pa /v $sys
        if ($LASTEXITCODE -ne 0) { throw "Embedded signature verification failed: $sys" }
        if ($env:GITHUB_STEP_SUMMARY) {
            'Portall Audio (kernel driver) signed with the same certificate: loads only on a PC in Windows test mode. See Install-PortallAudio.ps1.' |
                Out-File -LiteralPath $env:GITHUB_STEP_SUMMARY -Append -Encoding utf8
        }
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
