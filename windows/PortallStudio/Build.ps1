$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$csc = Join-Path $env:SystemRoot 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
if (!(Test-Path $csc)) { throw 'Compilateur .NET Framework 4.x absent.' }
$out = Join-Path $PSScriptRoot 'dist'
New-Item -ItemType Directory -Force $out | Out-Null
& $csc /nologo /target:winexe /platform:x64 /optimize+ /codepage:65001 /out:"$out\PortallStudio.exe" /reference:System.dll /reference:System.Core.dll /reference:System.Drawing.dll /reference:System.Windows.Forms.dll /reference:System.Web.Extensions.dll /reference:System.Net.Http.dll PortallStudio.cs
if ($LASTEXITCODE -ne 0) { throw 'Compilation Portall Studio échouée.' }
$p = Start-Process "$out\PortallStudio.exe" -ArgumentList '--self-test' -Wait -PassThru
if ($p.ExitCode -ne 0) { throw "Self-test failed: $($p.ExitCode)" }
Copy-Item README.md $out
Get-FileHash "$out\PortallStudio.exe" -Algorithm SHA256 | Format-List | Out-String | Set-Content "$out\SHA256.txt"
Write-Host "Portall Studio : $out\PortallStudio.exe"
