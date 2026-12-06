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
# Portall Widgets draws its pages with WebView2: Microsoft's SDK, restored from
# packages.config, gives the two libraries to build against and the loader to
# ship beside the program. The pages themselves travel inside the program.
$webview = Get-ChildItem -Directory -Path (Join-Path (Get-Location) 'packages') -Filter 'Microsoft.Web.WebView2.*' | Select-Object -First 1
if (-not $webview) { throw 'WebView2 SDK not restored: run nuget restore packages.config first' }
Copy-Item (Join-Path $webview.FullName 'lib\net462\Microsoft.Web.WebView2.Core.dll'), (Join-Path $webview.FullName 'lib\net462\Microsoft.Web.WebView2.WinForms.dll'), (Join-Path $webview.FullName 'runtimes\win-x64\native\WebView2Loader.dll') -Destination (Get-Location)
Copy-Item (Join-Path $webview.FullName 'LICENSE.txt') (Join-Path (Get-Location) 'LICENSE-WebView2.txt')
$pages = @(Get-ChildItem -File -Path (Join-Path (Get-Location) 'widgets') | ForEach-Object { '/resource:' + $_.FullName + ',widgets/' + $_.Name })
if ($pages.Count -lt 6) { throw 'Widget pages missing' }
& $csc /nologo /target:winexe /platform:x64 /optimize+ /out:PortallDisplay.exe /win32icon:Portall.ico /reference:System.dll /reference:System.Core.dll /reference:System.Drawing.dll /reference:System.Windows.Forms.dll /reference:System.Security.dll /reference:System.Web.Extensions.dll /reference:Microsoft.Web.WebView2.Core.dll /reference:Microsoft.Web.WebView2.WinForms.dll $pages PortallApp.cs PortallWidgets.cs PortallEngine.generated.cs
if ($LASTEXITCODE -ne 0) { throw 'GUI build failed' }
$p = Start-Process .\PortallDisplay.exe -ArgumentList '--self-test' -Wait -PassThru
if ($p.ExitCode -ne 0) { throw 'GUI client self-test failed' }
