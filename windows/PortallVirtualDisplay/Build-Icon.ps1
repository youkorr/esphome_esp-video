$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Drawing
Add-Type -TypeDefinition @'
using System.Runtime.InteropServices;
public static class PortallIconNative {
    [DllImport("user32.dll")] public static extern bool DestroyIcon(System.IntPtr h);
}
'@
# Same two-display design as the launcher SVG. Generate a multi-resolution ICO
# with classic 32-bit DIB entries, avoiding a dependency on external artwork.
$path = Join-Path $PSScriptRoot 'Portall.ico'
$entries = @()
foreach ($size in @(16,32,48,64,128,256)) {
    $bmp = New-Object Drawing.Bitmap($size,$size,[Drawing.Imaging.PixelFormat]::Format32bppArgb)
    $g = [Drawing.Graphics]::FromImage($bmp)
    $g.SmoothingMode = [Drawing.Drawing2D.SmoothingMode]::AntiAlias
    $g.ScaleTransform($size/64.0,$size/64.0)
    $blue = New-Object Drawing.SolidBrush([Drawing.Color]::FromArgb(38,56,121))
    $light = New-Object Drawing.SolidBrush([Drawing.Color]::FromArgb(109,156,255))
    $white = New-Object Drawing.SolidBrush([Drawing.Color]::FromArgb(237,245,255))
    $teal = New-Object Drawing.SolidBrush([Drawing.Color]::FromArgb(67,210,211))
    $g.FillEllipse($blue,0,0,64,64)
    $g.FillRectangle($light,9,13,34,25)
    $g.FillRectangle($white,13,17,26,17)
    $g.FillRectangle($white,24,38,4,7)
    $g.FillRectangle($white,17,44,18,3)
    $g.FillRectangle($blue,32,27,26,27)
    $g.FillRectangle($teal,34,29,22,23)
    $g.FillRectangle($white,38,33,14,15)
    $g.Dispose()
    foreach($brush in @($blue,$light,$white,$teal)){$brush.Dispose()}
    $ms = New-Object IO.MemoryStream
    $bw = New-Object IO.BinaryWriter($ms)
    $stride = [int]([Math]::Ceiling($size/32.0)*4)
    $bw.Write([int]40);$bw.Write([int]$size);$bw.Write([int]($size*2))
    $bw.Write([uint16]1);$bw.Write([uint16]32)
    $bw.Write([int]0);$bw.Write([int]($size*$size*4+$stride*$size))
    foreach($i in 1..4){$bw.Write([int]0)}
    for($y=$size-1;$y -ge 0;$y--){for($x=0;$x -lt $size;$x++){
        $pixel=$bmp.GetPixel($x,$y)
        $bw.Write([byte]$pixel.B);$bw.Write([byte]$pixel.G);$bw.Write([byte]$pixel.R);$bw.Write([byte]$pixel.A)
    }}
    # Alpha channel is authoritative for 32-bit icons.
    $bw.Write((New-Object byte[] ($stride*$size)))
    $bw.Flush()
    $entries += ,@($size,$ms.ToArray())
    $bw.Dispose();$bmp.Dispose()
}
$stream = [IO.File]::Create($path)
$writer = New-Object IO.BinaryWriter($stream)
try{
    $writer.Write([uint16]0);$writer.Write([uint16]1);$writer.Write([uint16]$entries.Count)
    $offset=6+16*$entries.Count
    foreach($entry in $entries){
        $dim=[byte]($entry[0]%256)
        $writer.Write($dim);$writer.Write($dim);$writer.Write([byte]0);$writer.Write([byte]0)
        $writer.Write([uint16]1);$writer.Write([uint16]32)
        $writer.Write([uint32]$entry[1].Length);$writer.Write([uint32]$offset)
        $offset+=$entry[1].Length
    }
    foreach($entry in $entries){$writer.Write([byte[]]$entry[1])}
}finally{$writer.Dispose()}
