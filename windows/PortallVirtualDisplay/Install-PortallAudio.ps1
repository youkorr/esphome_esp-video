# SPDX-License-Identifier: MIT
# Copyright (c) 2024-2026 youkorr
# Part of Portall: https://github.com/youkorr/esphome_esp-video
#
# Stages the development-signed Portall Audio driver on a TEST PC.
#
# Portall Audio is a kernel-mode driver. 64-bit Windows loads a kernel driver
# only when Microsoft signed it, or when the PC was started in test mode: the
# development certificate that is enough for the user-mode display driver is
# not enough here, whatever store it is in. This script changes no boot or
# security setting itself. It checks that the PC already runs in test mode,
# that the certificate of the SAME CI run is already trusted (installed by
# PortallSetup.exe from that run), then stages the driver. The Portall Display
# client creates the device when "Sortie Portall Audio" is chosen.
[CmdletBinding()]
param([switch]$Remove)
$ErrorActionPreference = 'Stop'
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = New-Object Security.Principal.WindowsPrincipal($identity)
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Ouvrez Windows PowerShell en administrateur, puis relancez ce script.'
}
$pnputil = Join-Path $env:SystemRoot 'System32\pnputil.exe'

if ($Remove) {
    # pnputil /enum-drivers names the staged copy oemNN.inf; find ours by its original name.
    $lines = & $pnputil /enum-drivers
    $published = $null
    $found = @()
    foreach ($line in $lines) {
        if ($line -match '^\s*[^:]+:\s+(oem\d+\.inf)\s*$') { $published = $Matches[1] }
        elseif ($line -match '(?i)portallaudio\.inf' -and $published) { $found += $published; $published = $null }
    }
    if (-not $found) { Write-Host 'Portall Audio n''est pas installe.'; return }
    foreach ($oem in ($found | Select-Object -Unique)) {
        & $pnputil /delete-driver $oem /uninstall /force
        Write-Host "Retire: $oem"
    }
    return
}

$start = (Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control').SystemStartOptions
if ($start -notmatch 'TESTSIGNING') {
    Write-Warning 'Windows n''est PAS demarre en mode test: Portall Audio ne peut pas se charger.'
    Write-Host 'Sur un PC de test seulement:'
    Write-Host '  1. Desactivez Secure Boot dans le BIOS/UEFI (sinon Windows refuse le mode test).'
    Write-Host '  2. Dans PowerShell administrateur:  bcdedit /set testsigning on'
    Write-Host '  3. Redemarrez, puis relancez ce script.'
    Write-Host 'Pour revenir en arriere:  bcdedit /set testsigning off  puis reactivez Secure Boot.'
    exit 1
}

$inf = Join-Path $PSScriptRoot 'PortallAudio.inf'
$cer = Join-Path $PSScriptRoot 'PortallDevelopment.cer'
foreach ($file in @($inf, $cer, (Join-Path $PSScriptRoot 'PortallAudio.sys'), (Join-Path $PSScriptRoot 'PortallAudio.cat'))) {
    if (-not (Test-Path -LiteralPath $file -PathType Leaf)) { throw "Fichier manquant: $file" }
}
$cert = New-Object System.Security.Cryptography.X509Certificates.X509Certificate2($cer)
foreach ($store in @('Root', 'TrustedPublisher')) {
    if (-not (Test-Path -LiteralPath "Cert:\LocalMachine\$store\$($cert.Thumbprint)")) {
        throw ('Le certificat de ce run n''est pas approuve sur ce PC. Installez d''abord ' +
               'PortallSetup.exe du MEME run GitHub Actions, puis relancez ce script.')
    }
}
# Stage only: the client creates the software device when the audio output is chosen.
& $pnputil /add-driver $inf
if ($LASTEXITCODE -notin @(0, 3010)) {
    throw "Windows a refuse le pilote (PnPUtil code $LASTEXITCODE)."
}
Write-Host 'Portall Audio est pret. Dans Portall Display, choisissez "Sortie Portall Audio".'
Write-Host 'Pour le retirer:  .\Install-PortallAudio.ps1 -Remove'
