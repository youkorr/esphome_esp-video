param(
    [string]$Server,
    [int]$Screen = 0,
    [ValidateRange(0,30)][int]$Fps = 0,
    [ValidateRange(0,1920)][int]$Width = 0,
    [ValidateRange(0,90)][int]$Quality = 0,
    [switch]$ForgetPairing,
    [switch]$Extend,
    [string]$DriverHelper = (Join-Path $PSScriptRoot 'PortallMonitor.exe'),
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
using System.Collections.Generic;
using System.Net.Sockets;
using System.Net.Security;
using System.Security.Authentication;
using System.Security.Cryptography;
using System.Runtime.InteropServices;
using System.Threading;
using System.Windows.Forms;

public static class PortallDisplay {
    [DllImport("user32.dll")] static extern bool SetProcessDpiAwarenessContext(IntPtr context);
    [DllImport("user32.dll")] static extern IntPtr SetThreadDpiAwarenessContext(IntPtr context);
    [DllImport("user32.dll")] static extern IntPtr GetThreadDpiAwarenessContext();
    [DllImport("user32.dll")] static extern bool AreDpiAwarenessContextsEqual(IntPtr a,IntPtr b);
    static readonly IntPtr PerMonitorV2=new IntPtr(-4);
    public static void DpiAware() {
        // Process default may already have been fixed by the host or WinForms.
        // Set the capture thread explicitly before enumerating or reading pixels.
        SetProcessDpiAwarenessContext(PerMonitorV2);
        if(!AreDpiAwarenessContextsEqual(GetThreadDpiAwarenessContext(),PerMonitorV2))
            SetThreadDpiAwarenessContext(PerMonitorV2);
        if(!AreDpiAwarenessContextsEqual(GetThreadDpiAwarenessContext(),PerMonitorV2))
            throw new InvalidOperationException("Impossible d'activer les coordonnees physiques DPI PerMonitorV2.");
    }

    [StructLayout(LayoutKind.Sequential, CharSet=CharSet.Unicode)]
    struct DisplayDevice {
        public int cb;
        [MarshalAs(UnmanagedType.ByValTStr,SizeConst=32)] public string DeviceName;
        [MarshalAs(UnmanagedType.ByValTStr,SizeConst=128)] public string DeviceString;
        public int StateFlags;
        [MarshalAs(UnmanagedType.ByValTStr,SizeConst=128)] public string DeviceID;
        [MarshalAs(UnmanagedType.ByValTStr,SizeConst=128)] public string DeviceKey;
    }
    [DllImport("user32.dll",CharSet=CharSet.Unicode)]
    static extern bool EnumDisplayDevices(string device,uint index,ref DisplayDevice data,uint flags);
    public static bool IsPortallMonitorId(string id) {
        if(String.IsNullOrEmpty(id)) return false;
        return id.StartsWith(@"MONITOR\PTL0001\",StringComparison.OrdinalIgnoreCase) ||
               id.StartsWith(@"\\?\DISPLAY#PTL0001#",StringComparison.OrdinalIgnoreCase);
    }
    [StructLayout(LayoutKind.Sequential)]
    struct NativeRect {
        public int Left,Top,Right,Bottom;
        public Rectangle Bounds {get{return Rectangle.FromLTRB(Left,Top,Right,Bottom);}}
    }
    [StructLayout(LayoutKind.Sequential,CharSet=CharSet.Unicode)]
    struct MonitorInfo {
        public int Size;
        public NativeRect Monitor,Work;
        public uint Flags;
        [MarshalAs(UnmanagedType.ByValTStr,SizeConst=32)] public string Name;
    }
    delegate bool MonitorCallback(IntPtr monitor,IntPtr dc,IntPtr rect,IntPtr data);
    [DllImport("user32.dll",SetLastError=true)]
    static extern bool EnumDisplayMonitors(IntPtr dc,IntPtr clip,MonitorCallback callback,IntPtr data);
    [DllImport("user32.dll",CharSet=CharSet.Unicode,SetLastError=true)]
    static extern bool GetMonitorInfo(IntPtr monitor,ref MonitorInfo info);
    sealed class LiveMonitor {
        public string DeviceName;
        public Rectangle Bounds;
        public bool Primary;
        public bool Portall;
        public string Ids;
    }
    static bool IsPortallOnly(string name,out string ids) {
        int portall=0,other=0;
        var list=new List<string>();
        for(uint i=0;;i++) {
            var d=new DisplayDevice();d.cb=Marshal.SizeOf(typeof(DisplayDevice));
            if(!EnumDisplayDevices(name,i,ref d,0))break;
            if((d.StateFlags&1)==0)continue;
            list.Add(d.DeviceID??"unknown");
            if(IsPortallMonitorId(d.DeviceID))portall++;else other++;
        }
        ids=String.Join(", ",list.ToArray());
        return portall==1&&other==0;
    }
    // Query Win32 on every poll: Screen.AllScreens is cached by WinForms and
    // this headless worker cannot rely on its display-change notifications.
    static List<LiveMonitor> LiveMonitors() {
        var list=new List<LiveMonitor>();
        bool valid=true;
        MonitorCallback callback=delegate(IntPtr handle,IntPtr dc,IntPtr rect,IntPtr data) {
            var info=new MonitorInfo();info.Size=Marshal.SizeOf(typeof(MonitorInfo));
            if(!GetMonitorInfo(handle,ref info)){valid=false;return false;}
            string ids;
            bool portall=IsPortallOnly(info.Name,out ids);
            list.Add(new LiveMonitor {DeviceName=info.Name,Bounds=info.Monitor.Bounds,Primary=(info.Flags&1)!=0,Portall=portall,Ids=ids});
            return true;
        };
        bool success=EnumDisplayMonitors(IntPtr.Zero,IntPtr.Zero,callback,IntPtr.Zero);
        GC.KeepAlive(callback);
        if(!success||!valid)throw new InvalidOperationException("Live Windows monitor enumeration failed; no screen sent.");
        return list;
    }
    static LiveMonitor SelectPortall(List<LiveMonitor> monitors) {
        LiveMonitor found=null;
        foreach(var m in monitors) if(m.Portall&&!m.Primary) {
            if(found!=null)throw new InvalidOperationException("Multiple Portall screens; refusing ambiguous capture");
            found=m;
        }
        if(found==null||found.Bounds.Width<=0||found.Bounds.Height<=0)return null;
        foreach(var m in monitors) if(m!=found&&m.Bounds.IntersectsWith(found.Bounds))
            throw new InvalidOperationException("Portall overlaps another screen. Choose Extend, not Duplicate. No desktop sent.");
        return found;
    }
    static LiveMonitor FindPortall() {return SelectPortall(LiveMonitors());}
    // Where the Portall screen is right now, or an empty rectangle: what
    // Portall Widgets places its board on. Never throws: a display that is
    // being changed reads as absent until the next look.
    public static Rectangle PortallBounds() {
        try { var m=FindPortall(); return m==null?Rectangle.Empty:m.Bounds; }
        catch(Exception) { return Rectangle.Empty; }
    }
    public static int WaitForPortall() { return WaitForPortall(null); }
    public static int WaitForPortall(System.Diagnostics.Process helper) {
        Console.WriteLine("Recherche du moniteur Portall via Win32 (PTL0001). Win+P > Etendre si necessaire.");
        string last="";
        for(int i=0;i<60;i++) {
            if(helper!=null && helper.HasExited) {
                uint code=unchecked((uint)helper.ExitCode);
                if(code==0x80070005)throw new InvalidOperationException("Portall helper: access denied. Administrator authorization is required.");
                if(code==0x800700B7)throw new InvalidOperationException("Portall helper: another software-device instance already exists. Close the other Portall session.");
                throw new InvalidOperationException("Portall helper stopped: 0x"+code.ToString("X8"));
            }
            var monitors=LiveMonitors();
            var desc=new StringBuilder();
            foreach(var m in monitors)desc.AppendLine("Ecran Windows: "+m.DeviceName+" "+m.Bounds+" "+m.Ids);
            string snapshot=desc.ToString();
            if(snapshot!=last){Console.Write(snapshot);last=snapshot;}
            var found=SelectPortall(monitors);
            if(found!=null) {
                Console.WriteLine("Portall extended screen: "+found.DeviceName+" "+found.Bounds);
                return 0; // Extended mode reselects by monitor identity, never by ordinal.
            }
            Thread.Sleep(1000);
        }
        throw new InvalidOperationException("No independent Portall monitor. Check signed driver and Windows Extend mode. No desktop sent.");
    }
    [StructLayout(LayoutKind.Sequential)]
    struct NativePoint { public int X,Y; }
    [StructLayout(LayoutKind.Sequential)]
    struct CursorInfo {
        public int Size;
        public uint Flags;
        public IntPtr Cursor;
        public NativePoint Position;
    }
    [StructLayout(LayoutKind.Sequential)]
    struct IconInfo {
        [MarshalAs(UnmanagedType.Bool)] public bool IsIcon;
        public uint HotspotX,HotspotY;
        public IntPtr Mask,Color;
    }
    [DllImport("user32.dll")] static extern bool GetCursorInfo(ref CursorInfo info);
    [DllImport("user32.dll")] static extern bool GetIconInfo(IntPtr icon,out IconInfo info);
    [DllImport("user32.dll")] static extern bool DrawIconEx(IntPtr dc,int x,int y,IntPtr icon,int w,int h,uint step,IntPtr brush,uint flags);
    [DllImport("gdi32.dll")] static extern bool DeleteObject(IntPtr obj);
    static Point CursorOrigin(Rectangle bounds,int x,int y,int hotX,int hotY) {
        return new Point(x-bounds.Left-hotX,y-bounds.Top-hotY);
    }
    // CopyFromScreen does not include the hardware cursor. Composite the
    // actual Windows cursor shape, with its hotspot, before JPEG encoding.
    static void DrawCursor(Graphics graphics,Rectangle bounds) {
        var c=new CursorInfo();c.Size=Marshal.SizeOf(typeof(CursorInfo));
        if(!GetCursorInfo(ref c)||(c.Flags&1)==0||c.Cursor==IntPtr.Zero)return;
        if(!bounds.Contains(c.Position.X,c.Position.Y))return;
        IconInfo icon;
        if(!GetIconInfo(c.Cursor,out icon))return;
        try {
            var p=CursorOrigin(bounds,c.Position.X,c.Position.Y,(int)icon.HotspotX,(int)icon.HotspotY);
            IntPtr dc=graphics.GetHdc();
            try {DrawIconEx(dc,p.X,p.Y,c.Cursor,0,0,0,IntPtr.Zero,3);}
            finally {graphics.ReleaseHdc(dc);}
        } finally {
            if(icon.Mask!=IntPtr.Zero)DeleteObject(icon.Mask);
            if(icon.Color!=IntPtr.Zero)DeleteObject(icon.Color);
        }
    }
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
        DpiAware();
        if(!IsPortallMonitorId(@"MONITOR\PTL0001\ABC") || IsPortallMonitorId(@"MONITOR\DEL1234\ABC") || IsPortallMonitorId(null)) throw new Exception("Monitor identity test failed");
        foreach(string good in new[]{"media playpause","media next","volume 4242 75","mute 7 1","master 0","master 100","mastermute 0"})
            if(!PcCommandAllowed(good))throw new Exception("PC command refused: "+good);
        foreach(string bad in new[]{"media shutdown","volume 0 5","volume 12 55 x","volume -3 5","mute 7 2","master 50 1","run cmd.exe","volume 12 5\r",""})
            if(PcCommandAllowed(bad))throw new Exception("PC command allowed: "+bad);
        var physical=new LiveMonitor {DeviceName="DISPLAY1",Primary=true,Bounds=new Rectangle(0,0,1920,1080)};
        var virtualMonitor=new LiveMonitor {DeviceName="DISPLAY9",Portall=true,Bounds=new Rectangle(1920,0,1024,640)};
        var layout=new List<LiveMonitor>{physical,virtualMonitor};
        if(SelectPortall(layout)!=virtualMonitor)throw new Exception("Independent monitor selection failed");
        virtualMonitor.Bounds=new Rectangle(0,0,1024,640);
        bool refused=false;
        try{SelectPortall(layout);}catch(InvalidOperationException){refused=true;}
        if(!refused)throw new Exception("Overlapping monitor was accepted");
        layout.Remove(virtualMonitor);
        if(SelectPortall(layout)!=null)throw new Exception("Physical fallback was accepted");
        LiveMonitors(); // Verify native layout and callback ABI on CI.
        if(Marshal.SizeOf(typeof(DisplayMode))!=220||!ValidNativeSize(1280,800)||!ValidNativeSize(800,1280)||ValidNativeSize(1920,1920))throw new Exception("Native display mode layout or bounds failed");
        byte[] tone=ToneBlock(10);
        if(tone.Length!=3528||tone[0]!=tone[2]||tone[1]!=tone[3]||ToneBlock(0)[0]!=0)throw new Exception("PCM test tone layout failed");
        var testMode=NewMode();testMode.Width=1280;testMode.Height=800;
        if(!ExactMode(testMode,1280,800)||ExactMode(testMode,1024,640))throw new Exception("Exact mode selection failed");
        if(CursorOrigin(new Rectangle(3200,-6,1024,640),3220,14,2,3)!=new Point(18,17))throw new Exception("Cursor hotspot mapping failed");
        if(CursorOrigin(new Rectangle(-1280,0,1280,800),-1270,20,1,2)!=new Point(9,18))throw new Exception("Negative desktop coordinate mapping failed");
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
    // DEVMODEW is 220 bytes. Only the display fields are used; leave driver
    // extra data and unrelated settings untouched. Explicit offsets match wingdi.h.
    [StructLayout(LayoutKind.Explicit,Size=220)]
    struct DisplayMode {
        [FieldOffset(68)] public ushort Size;
        [FieldOffset(70)] public ushort Extra;
        [FieldOffset(72)] public uint Fields;
        [FieldOffset(168)] public uint BitsPerPel;
        [FieldOffset(172)] public uint Width;
        [FieldOffset(176)] public uint Height;
        [FieldOffset(184)] public uint Frequency;
    }
    [DllImport("user32.dll",CharSet=CharSet.Unicode)]
    static extern bool EnumDisplaySettingsEx(string name,int index,ref DisplayMode mode,uint flags);
    [DllImport("user32.dll",CharSet=CharSet.Unicode)]
    static extern int ChangeDisplaySettingsEx(string name,ref DisplayMode mode,IntPtr hwnd,uint flags,IntPtr param);
    static DisplayMode NewMode(){var m=new DisplayMode();m.Size=220;return m;}
    static bool ValidNativeSize(int w,int h){return w>=320&&h>=320&&w<=1920&&h<=1920&&(long)w*h<=2073600;}
    static bool ExactMode(DisplayMode mode,int w,int h) {
        return mode.Width==(uint)w&&mode.Height==(uint)h;
    }
    static string ModeText(DisplayMode m) {
        return m.Width+" x "+m.Height+" @ "+m.Frequency+" Hz";
    }
    static LiveMonitor StablePanel(string name) {
        LiveMonitor previous=null;
        for(int i=0;i<30;i++) {
            var active=FindPortall();
            if(active!=null&&active.DeviceName==name) {
                if(previous!=null&&previous.Bounds==active.Bounds)return active;
                previous=active;
            }else previous=null;
            Thread.Sleep(150);
        }
        throw new InvalidOperationException("Le moniteur Portall n'est plus stable ou independant. Aucun autre ecran ne sera capture.");
    }
    static LiveMonitor FitPanel(string name,int w,int h) {
        var current=StablePanel(name);
        if(!ValidNativeSize(w,h)){
            Console.WriteLine("Dimensions du panneau indisponibles; resolution Windows conservee.");
            return current;
        }
        Console.WriteLine("Resolution native du panneau : "+w+" x "+h);
        var actual=NewMode();
        if(!EnumDisplaySettingsEx(name,-1,ref actual,0)){
            Console.WriteLine("Lecture du mode Windows impossible; conservation de l'ecran actif.");
            return current;
        }
        Console.WriteLine("Mode Windows physique : "+ModeText(actual)+" | Zone de capture : "+current.Bounds);
        if(current.Bounds.Width==w&&current.Bounds.Height==h&&ExactMode(actual,w,h))return current;
        if(!ExactMode(actual,w,h)) {
            var modes=new HashSet<string>();
            DisplayMode? selected=null;
            for(int index=0;index<512;index++) {
                var candidate=NewMode();
                if(!EnumDisplaySettingsEx(name,index,ref candidate,0))break;
                modes.Add(ModeText(candidate));
                if(!ExactMode(candidate,w,h)||candidate.BitsPerPel<32)continue;
                if(!selected.HasValue||candidate.Frequency==actual.Frequency)selected=candidate;
            }
            Console.WriteLine("Modes proposes : "+String.Join(", ",modes));
            if(selected.HasValue) {
                var mode=selected.Value;
                mode.Extra=0;
                // Preserve topology: only select the enumerated size, depth and refresh.
                mode.Fields=0x005C0000;
                int test=ChangeDisplaySettingsEx(name,ref mode,IntPtr.Zero,2,IntPtr.Zero);
                Console.WriteLine("Test du mode "+ModeText(mode)+" : "+test);
                if(test==0) {
                    var check=StablePanel(name);
                    if(check.Bounds!=current.Bounds)throw new InvalidOperationException("Topologie modifiee avant changement de resolution.");
                    int result=ChangeDisplaySettingsEx(name,ref mode,IntPtr.Zero,0,IntPtr.Zero);
                    Console.WriteLine("Application du mode Windows : "+result);
                    if(result==0) {
                        for(int i=0;i<40;i++) {
                            Thread.Sleep(100);
                            var active=FindPortall();
                            var confirmed=NewMode();
                            if(active!=null&&active.DeviceName==name&&active.Bounds.Width==w&&active.Bounds.Height==h&&
                               EnumDisplaySettingsEx(name,-1,ref confirmed,0)&&ExactMode(confirmed,w,h)){
                                Console.WriteLine("Resolution Portall adaptee : "+w+" x "+h);
                                return active;
                            }
                        }
                    }
                }
            }else Console.WriteLine("Mode natif absent des modes proposes par Windows.");
        }else Console.WriteLine("Le mode physique est deja natif; verification de la zone de capture DPI.");
        // A mode change is optional. Do not disconnect a working independent
        // display just because the OS keeps a different source resolution.
        var fallback=StablePanel(name);
        var finalMode=NewMode();
        if(EnumDisplaySettingsEx(name,-1,ref finalMode,0))
            Console.WriteLine("Mode Windows final : "+ModeText(finalMode));
        if(fallback.Bounds.Width==w&&fallback.Bounds.Height==h)
            Console.WriteLine("Zone de capture native : "+w+" x "+h);
        else
            Console.WriteLine("Resolution exacte non confirmee; transmission maintenue en "+fallback.Bounds.Width+" x "+fallback.Bounds.Height+", sans deformation.");
        return fallback;
    }
    const int AudioRate=44100, AudioSamples=882, AudioBlocks=100;
    static byte[] ToneBlock(int block) {
        byte[] pcm=new byte[AudioSamples*4];
        for(int i=0;i<AudioSamples;i++){
            int n=block*AudioSamples+i;
            double fade=Math.Min(1.0,Math.Min(n,AudioSamples*AudioBlocks-1-n)/882.0);
            short value=(short)(Math.Sin(2*Math.PI*440*n/AudioRate)*3932*fade);
            for(int ch=0;ch<2;ch++){
                int pos=i*4+ch*2;pcm[pos]=(byte)value;pcm[pos+1]=(byte)(value>>8);
            }
        }
        return pcm;
    }
    static int SyncOffset() {
        int value;
        return int.TryParse(Environment.GetEnvironmentVariable("PORTALL_AV_OFFSET_MS"), out value)
            ? Math.Max(-500, Math.Min(500, value)) : 0;
    }
    public static void AudioTest(string host) { SendAudio(host, 0); }
    public static void SendAudio(string host, int pid) {
        string file=PairFile(host);
        if(!File.Exists(file))throw new IOException("Appairez Portall Display avant le test audio.");
        byte[] saved=ProtectedData.Unprotect(File.ReadAllBytes(file),null,DataProtectionScope.CurrentUser);
        if(saved.Length!=64)throw new IOException("Appairage invalide.");
        byte[] key=new byte[32];Buffer.BlockCopy(saved,32,key,0,32);
        using(var tcp=new TcpClient()){
            if(!tcp.ConnectAsync(host,7252).Wait(4000))throw new TimeoutException("Test audio: serveur indisponible.");
            tcp.NoDelay=true;tcp.ReceiveTimeout=3000;tcp.SendTimeout=3000;
            using(var tls=new SslStream(tcp.GetStream(),false,(s,cert,chain,errors)=>{
                if(cert==null)return false;
                byte[] pin=Hash(cert.GetRawCertData());
                int diff=0;for(int i=0;i<32;i++)diff|=pin[i]^saved[i];return diff==0;
            })){
                tls.AuthenticateAsClient("Portall Display",null,SslProtocols.Tls12,false);
                Send(tls,Join(Encoding.ASCII.GetBytes(pid == 0 ? "PA01R" : "PA02R"),key));
                if(tls.ReadByte()!=1)throw new IOException("Test audio refuse: ouvrez Ecran secondaire et activez le test audio dans l'add-on.");
                if (pid != 0) {
                    var helper = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "PortallMonitor.exe");
                    using (var self = System.Diagnostics.Process.GetCurrentProcess())
                    using (var source = System.Diagnostics.Process.Start(new System.Diagnostics.ProcessStartInfo(
                            helper, "--app-audio " + Math.Max(0,pid) + " " + self.Id) {
                        UseShellExecute = false, RedirectStandardOutput = true, CreateNoWindow = true
                    })) {
                        try {
                            var input = source.StandardOutput.BaseStream;
                            int delayBlocks = Math.Max(0, SyncOffset()) / 20;
                            var slots = new byte[delayBlocks + 1][];
                            for(int i=0;i<slots.Length;i++) slots[i]=new byte[AudioSamples * 4];
                            int next=0;
                            Console.WriteLine(pid < 0 ? "Audio: choisissez Portall Audio dans le melangeur Windows." : "Audio: transmission de l'application selectionnee.");
                            while (true) {
                                byte[] packet=slots[next];
                                int offset = 0;
                                while (offset < packet.Length) {
                                    int read = input.Read(packet, offset, packet.Length - offset);
                                    if (read == 0) {
                                        source.WaitForExit();
                                        if (source.ExitCode != 0) throw new IOException("Capture indisponible pour cette application ou cette version de Windows.");
                                        return;
                                    }
                                    offset += read;
                                }
                                next=(next+1)%slots.Length;
                                Send(tls, slots[next]);
                            }
                        } finally {
                            if (!source.HasExited) source.Kill();
                        }
                    }
                }
                Console.WriteLine("Audio: test 440 Hz, stereo 44100 Hz / 16 bits, 2 secondes.");
                var clock=System.Diagnostics.Stopwatch.StartNew();
                for(int block=0;block<AudioBlocks;block++){
                    Send(tls,ToneBlock(block));
                    if(tls.ReadByte()!=1)throw new IOException("Audio suspendu ou deconnecte.");
                    int delay=(block+1)*20-(int)clock.ElapsedMilliseconds;
                    if(delay>0)Thread.Sleep(delay);
                }
                Console.WriteLine("Audio: test transmis. Confirmez le son sur le panneau.");
            }
        }
    }
    // The PC page: PortallMonitor.exe --pc-status reads what plays, the volumes
    // and the load; this relays its lines to the add-on on port 7253 over TLS,
    // with the saved pairing key, and hands the commands pressed on the panel
    // back to it. A status replaces the one still waiting; a cover never does.
    static readonly System.Text.RegularExpressions.Regex PcCommand=new System.Text.RegularExpressions.Regex(
        @"^(media (playpause|next|previous)|volume [1-9][0-9]{0,9} [0-9]{1,3}|mute [1-9][0-9]{0,9} [01]|master [0-9]{1,3}|mastermute [01])$");
    public static bool PcCommandAllowed(string line){return line!=null&&PcCommand.IsMatch(line);}
    public static void RunPc(string host) {
        string file=PairFile(host);
        if(!File.Exists(file))throw new IOException("Appairez Portall Display avant la page PC.");
        byte[] saved=ProtectedData.Unprotect(File.ReadAllBytes(file),null,DataProtectionScope.CurrentUser);
        if(saved.Length!=64)throw new IOException("Appairage invalide.");
        byte[] key=new byte[32];Buffer.BlockCopy(saved,32,key,0,32);
        string helperPath=Path.Combine(AppDomain.CurrentDomain.BaseDirectory,"PortallMonitor.exe");
        if(!File.Exists(helperPath))throw new IOException("PortallMonitor.exe absent : reinstallez PortallSetup.");
        var outbox=new List<string>();
        object guard=new object();
        System.Diagnostics.Process helper;
        using(var self=System.Diagnostics.Process.GetCurrentProcess())
            helper=System.Diagnostics.Process.Start(new System.Diagnostics.ProcessStartInfo(helperPath,"--pc-status "+self.Id){
                UseShellExecute=false,CreateNoWindow=true,RedirectStandardOutput=true,RedirectStandardInput=true,
                StandardOutputEncoding=new UTF8Encoding(false)});
        if(helper==null)throw new IOException("Assistant PC non demarre.");
        using(helper) {
            var reader=new Thread(()=>{
                try {
                    string line;
                    while((line=helper.StandardOutput.ReadLine())!=null) {
                        // What the PC is made of is the widgets' business, not the page's.
                        if(line.StartsWith("{\"t\":\"scan\"",StringComparison.Ordinal))continue;
                        lock(guard) {
                            if(line.StartsWith("{\"t\":\"status\"",StringComparison.Ordinal))
                                outbox.RemoveAll(m=>m.StartsWith("{\"t\":\"status\"",StringComparison.Ordinal));
                            outbox.Add(line);
                            while(outbox.Count>8)outbox.RemoveAt(0);
                        }
                    }
                } catch(IOException){} catch(ObjectDisposedException){}
            }){IsBackground=true};
            reader.Start();
            using(var tcp=new TcpClient()) {
                if(!tcp.ConnectAsync(host,7253).Wait(5000))throw new TimeoutException("Page PC : serveur indisponible.");
                tcp.NoDelay=true;tcp.ReceiveTimeout=8000;tcp.SendTimeout=8000;
                using(var tls=new SslStream(tcp.GetStream(),false,(s,cert,chain,errors)=>{
                    if(cert==null)return false;
                    byte[] pin=Hash(cert.GetRawCertData());
                    int diff=0;for(int i=0;i<32;i++)diff|=pin[i]^saved[i];return diff==0;
                })) {
                    tls.AuthenticateAsClient("Portall Display",null,SslProtocols.Tls12,false);
                    Send(tls,Join(Encoding.ASCII.GetBytes("PS01R"),key));
                    if(tls.ReadByte()!=1)throw new IOException("Page PC refusee : l'ecran secondaire n'est pas connecte.");
                    Console.WriteLine("PC: page PC reliee a l'ecran.");
                    var input=helper.StandardInput;
                    while(true) {
                        if(helper.HasExited)throw new IOException("Assistant PC arrete ("+helper.ExitCode+").");
                        string next=null;
                        lock(guard){if(outbox.Count>0){next=outbox[0];outbox.RemoveAt(0);}}
                        byte[] payload=next==null?new byte[0]:Encoding.UTF8.GetBytes(next);
                        int n=payload.Length;
                        Send(tls,Join(new byte[]{(byte)(n>>24),(byte)(n>>16),(byte)(n>>8),(byte)n},payload));
                        byte[] head=Read(tls,4);
                        int size=(head[0]<<24)|(head[1]<<16)|(head[2]<<8)|head[3];
                        if(size<0||size>65536)throw new IOException("Page PC : reponse invalide.");
                        if(size>0) {
                            foreach(string line in Encoding.ASCII.GetString(Read(tls,size)).Split('\n')) {
                                if(line.Length==0)continue;
                                if(!PcCommandAllowed(line))throw new IOException("Page PC : commande refusee.");
                                input.WriteLine(line);
                            }
                            input.Flush();
                        }
                        // Queued lines (a cover, then its status) go out at once;
                        // otherwise ask five times a second, which is how fast a
                        // press on the panel reaches the PC.
                        Thread.Sleep(next==null?200:10);
                    }
                }
            }
        }
    }
    public static void Run(string host,int screen,int fps,int width,int quality,bool forget,bool extend) {
        DpiAware();
        Rectangle bounds;
        string selectedName;
        if(extend) {
            var selected=FindPortall();
            if(selected==null)throw new InvalidOperationException("Portall monitor is not independently active");
            bounds=selected.Bounds;selectedName=selected.DeviceName;
        } else {
            var screens=Screen.AllScreens;
            if(screen<0||screen>=screens.Length)throw new ArgumentException("Invalid screen index");
            bounds=screens[screen].Bounds;selectedName=screens[screen].DeviceName;
        }
        Console.WriteLine("Connexion au serveur Portall: "+host+":7251");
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
                    Send(tls,Join(Encoding.ASCII.GetBytes(extend?"PD04R":"PD02R"),key));
                    if(tls.ReadByte()!=1)throw new Exception("Pairing rejected; use -ForgetPairing");
                } else {
                    byte[] nonce=new byte[32];
                    using(var rng=RandomNumberGenerator.Create())rng.GetBytes(nonce);
                    Send(tls,Join(Encoding.ASCII.GetBytes(extend?"PD04P":"PD02P"),Hash(nonce)));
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
                if(extend) {
                    byte[] geometry=Read(tls,4);
                    int nativeW=((int)geometry[0]<<8)|geometry[1],nativeH=((int)geometry[2]<<8)|geometry[3];
                    var fitted=FitPanel(selectedName,nativeW,nativeH);
                    bounds=fitted.Bounds;
                    if(ValidNativeSize(nativeW,nativeH))width=Math.Min(width,nativeW);
                }
                tcp.ReceiveTimeout=6000;
                Console.WriteLine("Connected. "+fps+" fps / "+width+" px / JPEG "+quality+". Ctrl+C to stop.");
                var stats=System.Diagnostics.Stopwatch.StartNew();
                var videoClock=System.Diagnostics.Stopwatch.StartNew();
                byte[] lastVideo=null;
                int videoDelay=extend ? Math.Max(0,-SyncOffset()) : 0;
                var history=new Queue<KeyValuePair<long,byte[]>>();
                bool allowed=!extend, paused=false;
                int count=0; long bytes=0;
                using(var bitmap=new Bitmap(bounds.Width,bounds.Height,PixelFormat.Format24bppRgb))
                using(var graphics=Graphics.FromImage(bitmap)) {
                    while(true) {
                        if(extend&&!allowed) {
                            history.Clear();lastVideo=null;
                            if(!paused){Console.WriteLine("En veille : ecran secondaire ferme, capture suspendue.");paused=true;}
                            var current=FindPortall();
                            if(current==null||current.DeviceName!=selectedName||current.Bounds!=bounds)
                                throw new InvalidOperationException("Portall monitor changed during standby; reconnect.");
                            Send(tls,new byte[4]);
                            int demand=tls.ReadByte();
                            if(demand!=0&&demand!=1)throw new IOException("Portall control disconnected");
                            allowed=demand==1;
                            if(!allowed){Thread.Sleep(500);continue;}
                            Console.WriteLine("Ecran secondaire actif : reprise du flux video.");
                            paused=false;stats.Restart();count=0;bytes=0;
                        }
                        var timer=System.Diagnostics.Stopwatch.StartNew();
                        if(extend) {
                            var current=FindPortall();
                            if(current==null || current.DeviceName!=selectedName || current.Bounds!=bounds)
                                throw new InvalidOperationException("Portall monitor changed or disconnected; reconnect. No other screen will be captured.");
                        }
                        long captured=videoClock.ElapsedMilliseconds;
                        graphics.CopyFromScreen(bounds.Location,Point.Empty,bounds.Size);
                        if(extend) {
                            var current=FindPortall();
                            if(current==null||current.DeviceName!=selectedName||current.Bounds!=bounds)
                                throw new InvalidOperationException("Portall changed during capture; frame discarded.");
                        }
                        DrawCursor(graphics,bounds);
                        byte[] frame=Encode(bitmap,width,quality);
                        if(frame.Length>2097152)throw new Exception("JPEG too large: lower quality");
                        if(videoDelay>0) {
                            history.Enqueue(new KeyValuePair<long,byte[]>(captured,frame));
                            long due=videoClock.ElapsedMilliseconds-videoDelay;
                            if(lastVideo==null) lastVideo=frame;
                            while(history.Count>0 && history.Peek().Key<=due)
                                lastVideo=history.Dequeue().Value;
                            frame=lastVideo;
                        }
                        int n=frame.Length;
                        byte[] header = new byte[]{(byte)(n>>24),(byte)(n>>16),(byte)(n>>8),(byte)n};
                        tls.Write(header,0,header.Length);
                        tls.Write(frame,0,frame.Length); tls.Flush();
                        int ack=tls.ReadByte();
                        if(ack!=1&&!(extend&&ack==0))throw new IOException("Frame rejected or disconnected");
                        allowed=ack==1;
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
$helper = $null
try {
    if ($Extend) {
        if (-not (Test-Path -LiteralPath $DriverHelper -PathType Leaf)) {
            throw "PortallMonitor.exe introuvable. Installer d'abord le pilote Portall signe et placer l'assistant a cote du script."
        }
        $helper = Start-Process -FilePath $DriverHelper -ArgumentList @('--parent',"$PID") -PassThru -NoNewWindow
        $Screen = [PortallDisplay]::WaitForPortall()
        if ($helper.HasExited) { throw "Le peripherique virtuel Portall n'a pas pu demarrer." }
    }
    [PortallDisplay]::Run($Server,$Screen,$Fps,$Width,$Quality,[bool]$ForgetPairing,[bool]$Extend)
} finally {
    if ($helper) {
        if (-not $helper.HasExited) { Stop-Process -Id $helper.Id -ErrorAction SilentlyContinue }
        $helper.Dispose()
    }
}
