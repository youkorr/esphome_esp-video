$ErrorActionPreference = 'Stop'
$csc = Join-Path $env:SystemRoot 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
& (Join-Path $PSScriptRoot 'Build-Icon.ps1')
$source = Get-Content ..\..\tools\PortallDisplay.ps1 -Raw
$start = $source.IndexOf("using System;")
$end = $source.IndexOf("`n'@", $start)
if ($start -lt 0 -or $end -lt 0) { throw 'Cannot extract shared client engine' }
$engine = $source.Substring($start, $end-$start)
# Ensure the pairing question ends in a newline for GUI redirected output.
$engine = $engine.Replace('Console.Write("Comparez', 'Console.WriteLine("Comparez')
[IO.File]::WriteAllText((Join-Path (Get-Location) 'PortallEngine.generated.cs'),$engine)
& $csc /nologo /target:winexe /platform:x64 /optimize+ /out:PortallDisplay.exe /win32icon:Portall.ico /reference:System.dll /reference:System.Core.dll /reference:System.Drawing.dll /reference:System.Windows.Forms.dll /reference:System.Security.dll PortallApp.cs PortallEngine.generated.cs
if ($LASTEXITCODE -ne 0) { throw 'GUI build failed' }
$p = Start-Process .\PortallDisplay.exe -ArgumentList '--self-test' -Wait -PassThru
if ($p.ExitCode -ne 0) { throw 'GUI client self-test failed' }
