param(
    [string]$Server,
    [int]$Screen = 0,
    [ValidateRange(1,30)][int]$Fps = 15,
    [ValidateRange(320,1920)][int]$Width = 1280,
    [ValidateRange(20,90)][int]$Quality = 65,
    [switch]$SelfTest,
    [switch]$ListScreens
)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Drawing,System.Windows.Forms
Add-Type -ReferencedAssemblies System.dll,System.Core.dll,System.Drawing.dll,System.Windows.Forms.dll -TypeDefinition @'
using System;
using System.Drawing;
using System.Drawing.Imaging;
using System.IO;
using System.Net.Sockets;
using System.Net.Security;
using System.Security.Authentication;
using System.Security.Cryptography;
using System.Runtime.InteropServices;
using System.Threading;
using System.Windows.Forms;

public static class PortallDisplay {
    [DllImport("user32.dll")] static extern bool SetProcessDPIAware();
    public static void DpiAware() { SetProcessDPIAware(); }
    public static byte[] Encode(Bitmap source, int width, int quality) {
        double scale = Math.Min(1.0, Math.Min((double)width/source.Width,
                       Math.Min(1920.0/source.Height,
                       Math.Sqrt(2073600.0 / ((double)source.Width*source.Height)))));
        int w = Math.Max(1,(int)(source.Width*scale));
        int h = Math.Max(1,(int)(source.Height*scale));
        using (var resized = new Bitmap(w,h,PixelFormat.Format24bppRgb))
        using (var graphics = Graphics.FromImage(resized))
        using (var output = new MemoryStream())
        using (var parameters = new EncoderParameters(1)) {
            graphics.DrawImage(source,0,0,w,h);
            ImageCodecInfo codec = Array.Find(ImageCodecInfo.GetImageEncoders(),
                                              c => c.MimeType == "image/jpeg");
            parameters.Param[0] = new EncoderParameter(Encoder.Quality,(long)quality);
            resized.Save(output,codec,parameters);
            return output.ToArray();
        }
    }
    public static void SelfTest() {
        using (var b = new Bitmap(64,32)) {
            byte[] data = Encode(b,320,65);
            if(data[0]!=255 || data[1]!=216 || data[data.Length-1]!=217)
                throw new Exception("JPEG encoding failed");
        }
    }
    public static void Run(string host,string code,int screen,int fps,int width,int quality) {
        DpiAware();
        string[] parts = code.Trim().Split('-');
        if(parts.Length!=2 || !System.Text.RegularExpressions.Regex.IsMatch(parts[0],@"^[0-9a-fA-F]{24}$")
           || !System.Text.RegularExpressions.Regex.IsMatch(parts[1],@"^[0-9]{8}$"))
            throw new ArgumentException("Invalid pairing code");
        var screens = Screen.AllScreens;
        if(screen<0 || screen>=screens.Length) throw new ArgumentException("Invalid screen index");
        Rectangle bounds = screens[screen].Bounds;
        using (var tcp = new TcpClient()) {
            var task = tcp.ConnectAsync(host,7251);
            if(!task.Wait(5000)) throw new TimeoutException("Connection timeout");
            tcp.NoDelay=true;
            tcp.ReceiveTimeout=6000; tcp.SendTimeout=6000;
            using(var tls = new SslStream(tcp.GetStream(),false,(s,cert,chain,errors)=>{
                if(cert==null)return false;
                using(var hash=SHA256.Create()) {
                    string pin=BitConverter.ToString(hash.ComputeHash(cert.GetRawCertData())).Replace("-","").Substring(0,24);
                    return String.Equals(pin,parts[0],StringComparison.OrdinalIgnoreCase);
                }
            })) {
                tls.AuthenticateAsClient("Portall Display",null,SslProtocols.Tls12,false);
                var auth=System.Text.Encoding.ASCII.GetBytes("PD01"+parts[1]);
                tls.Write(auth,0,auth.Length); tls.Flush();
                if(tls.ReadByte()!=1) throw new Exception("Pairing rejected");
                Console.WriteLine("Connected. Ctrl+C to stop.");
                using(var bitmap=new Bitmap(bounds.Width,bounds.Height,PixelFormat.Format24bppRgb))
                using(var graphics=Graphics.FromImage(bitmap)) {
                    while(true) {
                        var timer=System.Diagnostics.Stopwatch.StartNew();
                        graphics.CopyFromScreen(bounds.Location,Point.Empty,bounds.Size);
                        byte[] frame=Encode(bitmap,width,quality);
                        if(frame.Length>2097152)throw new Exception("JPEG too large: lower quality");
                        int n=frame.Length;
                        byte[] header = new byte[]{(byte)(n>>24),(byte)(n>>16),(byte)(n>>8),(byte)n};
                        tls.Write(header,0,header.Length);
                        tls.Write(frame,0,frame.Length); tls.Flush();
                        if(tls.ReadByte()!=1) throw new IOException("Frame rejected or disconnected");
                        int delay=1000/fps-(int)timer.ElapsedMilliseconds;
                        if(delay>0)Thread.Sleep(delay);
                    }
                }
            }
        }
    }
}
'@
if ($SelfTest) { [PortallDisplay]::SelfTest(); Write-Host "Portall Display JPEG self-test passed"; exit }
[PortallDisplay]::DpiAware()
if ($ListScreens) {
    $i=0
    [System.Windows.Forms.Screen]::AllScreens | ForEach-Object { Write-Host "$i : $($_.DeviceName) $($_.Bounds)"; $i++ }
    exit
}
if (-not $Server) { $Server = Read-Host "Adresse IP Portall" }
$secure = Read-Host "Code affiche sur l'ESP32-P4" -AsSecureString
$ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
try {
    $code = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr)
    [PortallDisplay]::Run($Server,$code,$Screen,$Fps,$Width,$Quality)
} finally {
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr)
}
