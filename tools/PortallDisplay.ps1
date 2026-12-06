param(
    [string]$Server,
    [int]$Screen = 0,
    [ValidateRange(0,30)][int]$Fps = 0,
    [ValidateRange(0,1920)][int]$Width = 0,
    [ValidateRange(0,90)][int]$Quality = 0,
    [switch]$ForgetPairing,
    [switch]$SelfTest,
    [switch]$ListScreens
)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Drawing,System.Windows.Forms
Add-Type -ReferencedAssemblies System.dll,System.Core.dll,System.Drawing.dll,System.Windows.Forms.dll,System.Security.dll -TypeDefinition @'
using System;
using System.Drawing;
using System.Drawing.Imaging;
using System.IO;
using System.Text;
using System.Globalization;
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
            parameters.Param[0] = new EncoderParameter(System.Drawing.Imaging.Encoder.Quality,(long)quality);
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
    static byte[] Hash(byte[] b) { using(var h=SHA256.Create())return h.ComputeHash(b); }
    static byte[] Join(params byte[][] arrays) {
        using(var m=new MemoryStream()) {
            foreach(var a in arrays)m.Write(a,0,a.Length);
            return m.ToArray();
        }
    }
    static byte[] Read(SslStream s,int n) {
        byte[] b=new byte[n]; int p=0;
        while(p<n) { int got=s.Read(b,p,n-p);if(got==0)throw new EndOfStreamException();p+=got; }
        return b;
    }
    static void Send(SslStream s,byte[] b) { s.Write(b,0,b.Length);s.Flush(); }
    public static string Sas(byte[] pin,byte[] client,byte[] server) {
        byte[] d=Hash(Join(Encoding.ASCII.GetBytes("PD02"),pin,client,server));
        uint n=((uint)d[0]<<24)|((uint)d[1]<<16)|((uint)d[2]<<8)|d[3];
        return (n%1000000).ToString("D6",CultureInfo.InvariantCulture);
    }
    static string PairFile(string host) {
        string folder=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"PortallDisplay");
        Directory.CreateDirectory(folder);
        return Path.Combine(folder,BitConverter.ToString(Hash(Encoding.UTF8.GetBytes(host.ToLowerInvariant()))).Replace("-","")+".pair");
    }
    public static void Run(string host,int screen,int fps,int width,int quality,bool forget) {
        DpiAware();
        var screens = Screen.AllScreens;
        if(screen<0 || screen>=screens.Length) throw new ArgumentException("Invalid screen index");
        Rectangle bounds = screens[screen].Bounds;
        string file=PairFile(host);
        if(forget && File.Exists(file)) File.Delete(file);
        byte[] saved=null;
        if(File.Exists(file)) {
            saved=ProtectedData.Unprotect(File.ReadAllBytes(file),null,DataProtectionScope.CurrentUser);
            if(saved.Length!=64)throw new Exception("Invalid saved pairing; use -ForgetPairing");
        }
        byte[] peerPin=null;
        using (var tcp = new TcpClient()) {
            var task = tcp.ConnectAsync(host,7251);
            if(!task.Wait(5000)) throw new TimeoutException("Connection timeout");
            tcp.NoDelay=true;
            tcp.ReceiveTimeout=100000; tcp.SendTimeout=6000;
            using(var tls = new SslStream(tcp.GetStream(),false,(s,cert,chain,errors)=>{
                if(cert==null)return false;
                peerPin=Hash(cert.GetRawCertData());
                if(saved==null)return true; // only nonces before manual SAS verification
                int diff=0;for(int i=0;i<32;i++)diff|=peerPin[i]^saved[i];
                return diff==0;
            })) {
                tls.AuthenticateAsClient("Portall Display",null,SslProtocols.Tls12,false);
                if(saved!=null) {
                    byte[] key=new byte[32];Buffer.BlockCopy(saved,32,key,0,32);
                    Send(tls,Join(Encoding.ASCII.GetBytes("PD02R"),key));
                    if(tls.ReadByte()!=1)throw new Exception("Pairing rejected; use -ForgetPairing");
                } else {
                    byte[] nonce=new byte[32];
                    using(var rng=RandomNumberGenerator.Create())rng.GetBytes(nonce);
                    Send(tls,Join(Encoding.ASCII.GetBytes("PD02P"),Hash(nonce)));
                    byte[] remote=Read(tls,32);Send(tls,nonce);
                    Console.WriteLine("Code: "+Sas(peerPin,nonce,remote));
                    Console.Write("Comparez avec l'ESP32-P4. Codes identiques ? (o/N): ");
                    string answer=Console.ReadLine();
                    if(!String.Equals(answer,"o",StringComparison.OrdinalIgnoreCase)) {
                        Send(tls,new byte[]{0});return;
                    }
                    Send(tls,new byte[]{1});
                    Console.WriteLine("Appuyez sur Autoriser sur l'ecran Portall.");
                    if(tls.ReadByte()!=1)throw new Exception("Pairing rejected or expired");
                    byte[] key=Read(tls,32);
                    File.WriteAllBytes(file,ProtectedData.Protect(Join(peerPin,key),null,DataProtectionScope.CurrentUser));
                }
                byte[] profile=Read(tls,4);
                fps=fps==0?profile[0]:fps;
                width=width==0?((int)profile[1]<<8)|profile[2]:width;
                quality=quality==0?profile[3]:quality;
                if(fps<1||fps>30||width<320||width>1920||quality<20||quality>90)
                    throw new ArgumentException("Invalid display settings");
                tcp.ReceiveTimeout=6000;
                Console.WriteLine("Connected. "+fps+" fps / "+width+" px / JPEG "+quality+". Ctrl+C to stop.");
                var stats=System.Diagnostics.Stopwatch.StartNew();
                int count=0; long bytes=0;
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
                        count++;bytes+=frame.Length;
                        if(stats.ElapsedMilliseconds>=5000) {
                            double sec=stats.Elapsed.TotalSeconds;
                            Console.WriteLine(String.Format(CultureInfo.InvariantCulture,"{0:F1} fps | {1:F2} Mbit/s JPEG",count/sec,bytes*8/1e6/sec));
                            stats.Restart();count=0;bytes=0;
                        }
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
[PortallDisplay]::Run($Server,$Screen,$Fps,$Width,$Quality,[bool]$ForgetPairing)
