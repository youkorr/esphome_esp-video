param(
    [string]$Server,
    [int]$Screen = 0,
    [ValidateRange(0,60)][int]$Fps = 0,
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
using System.Threading.Tasks;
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
    static readonly ImageCodecInfo JpegCodec = Array.Find(ImageCodecInfo.GetImageEncoders(), c => c.MimeType == "image/jpeg");
    static byte[] SaveJpeg(Bitmap source,int quality,MemoryStream scratch) {
        if(scratch==null)using(var output=new MemoryStream())return SaveJpeg(source,quality,output);
        scratch.SetLength(0);scratch.Position=0;
        using(var parameters=new EncoderParameters(1)) {
            parameters.Param[0]=new EncoderParameter(System.Drawing.Imaging.Encoder.Quality,(long)quality);
            source.Save(scratch,JpegCodec,parameters);
            return scratch.ToArray();
        }
    }
    public static byte[] Encode(Bitmap source,int width,int quality) {return Encode(source,width,quality,null);}
    static byte[] Encode(Bitmap source,int width,int quality,MemoryStream scratch) {
        double scale=Math.Min(1.0,Math.Min((double)width/source.Width,
            Math.Min(1920.0/source.Height,Math.Sqrt(2073600.0/((double)source.Width*source.Height)))));
        int w=Math.Max(1,(int)(source.Width*scale)),h=Math.Max(1,(int)(source.Height*scale));
        // At native panel geometry, do not allocate and draw a second full bitmap.
        if(w==source.Width&&h==source.Height&&source.PixelFormat==PixelFormat.Format24bppRgb)
            return SaveJpeg(source,quality,scratch);
        using(var resized=new Bitmap(w,h,PixelFormat.Format24bppRgb))
        using(var graphics=Graphics.FromImage(resized)) {
            graphics.DrawImage(source,0,0,w,h);
            return SaveJpeg(resized,quality,scratch);
        }
    }
    sealed class CapturedFrame {
        public byte[] Jpeg; public long At; public double CaptureMs,EncodeMs; public int Quality,View;
    }
    static void CheckCaptureTarget(string name,Rectangle bounds) {
        var current=FindPortall();
        if(current==null||current.DeviceName!=name||current.Bounds!=bounds)
            throw new InvalidOperationException("Portall monitor changed or disconnected; reconnect. No other screen will be captured.");
    }
    // Optional native backend. Load only the exact companion beside the
    // installed executable, never a DLL discovered through the working directory.
    sealed class GpuCapture : IDisposable {
        [DllImport("kernel32.dll",CharSet=CharSet.Unicode,SetLastError=true)]
        static extern IntPtr LoadLibraryEx(string path,IntPtr file,uint flags);
        [DllImport("kernel32.dll",CharSet=CharSet.Ansi,ExactSpelling=true)]
        static extern IntPtr GetProcAddress(IntPtr module,string name);
        [DllImport("kernel32.dll")] static extern bool FreeLibrary(IntPtr module);
        [UnmanagedFunctionPointer(CallingConvention.StdCall)] delegate int Abi();
        [UnmanagedFunctionPointer(CallingConvention.StdCall,CharSet=CharSet.Unicode)]
        delegate int Open(string name,int left,int top,int width,int height,int cursor,out IntPtr handle,
            [Out] StringBuilder adapter,int chars,out uint vendor);
        [UnmanagedFunctionPointer(CallingConvention.StdCall)]
        delegate int ReadFrame(IntPtr handle,IntPtr dest,int stride,int width,int height);
        [UnmanagedFunctionPointer(CallingConvention.StdCall)] delegate void Close(IntPtr handle);
        IntPtr module,handle;
        Open open;ReadFrame read;Close close;
        readonly string mode;
        bool disabled,hasFrame,baked;
        long opened,lastFrame;
        public string Backend {get{return handle!=IntPtr.Zero?"WGC/D3D11":"GDI";}}
        public GpuCapture(string selected){mode=selected;disabled=mode=="cpu";}
        static string LibraryPath(){return Path.Combine(AppDomain.CurrentDomain.BaseDirectory,"PortallCapture.dll");}
        T Export<T>(string name) where T:class {
            IntPtr address=GetProcAddress(module,name);
            if(address==IntPtr.Zero)throw new IOException("Missing GPU export "+name);
            return Marshal.GetDelegateForFunctionPointer(address,typeof(T)) as T;
        }
        void Load(){
            if(module!=IntPtr.Zero)return;
            module=LoadLibraryEx(LibraryPath(),IntPtr.Zero,0x00000100|0x00000800);
            if(module==IntPtr.Zero)throw new IOException("PortallCapture.dll unavailable ("+Marshal.GetLastWin32Error()+")");
            if(Export<Abi>("PortallCaptureAbi")()!=1)throw new IOException("GPU ABI mismatch");
            open=Export<Open>("PortallCaptureOpen");read=Export<ReadFrame>("PortallCaptureRead");close=Export<Close>("PortallCaptureClose");
        }
        public static void SelfTest(){
            if(!File.Exists(LibraryPath()))return; // PowerShell-only deployment.
            using(var g=new GpuCapture("auto")){
                g.Load();
                var primary=Screen.PrimaryScreen;
                if(primary==null)return;
                var b=primary.Bounds;
                IntPtr rejected;uint vendor;
                int hr=g.open(primary.DeviceName,b.Left,b.Top,b.Width,b.Height,0,out rejected,new StringBuilder(128),128,out vendor);
                if(rejected!=IntPtr.Zero){g.close(rejected);throw new Exception("GPU accepted physical screen");}
                if(hr>=0)throw new Exception("GPU did not reject primary screen");
            }
        }
        void Fallback(string reason){
            Pause();disabled=true;
            Console.WriteLine("Capture GPU -> GDI : "+reason);
        }
        public void Pause(){
            if(handle!=IntPtr.Zero){close(handle);handle=IntPtr.Zero;}
            hasFrame=false;
        }
        // -1 uses existing GDI, 0 skips unchanged frame, 1 supplies BGR24.
        public int Capture(Bitmap bitmap,Rectangle bounds,string name,bool cursor,long now){
            if(disabled)return -1;
            try{
                if(handle!=IntPtr.Zero&&baked!=cursor)Pause();
                if(handle==IntPtr.Zero){
                    Load();var adapter=new StringBuilder(128);uint vendor;
                    int hr=open(name,bounds.Left,bounds.Top,bounds.Width,bounds.Height,cursor?1:0,out handle,adapter,adapter.Capacity,out vendor);
                    if(hr<0||handle==IntPtr.Zero){Fallback("WGC 0x"+unchecked((uint)hr).ToString("X8"));return -1;}
                    opened=now;lastFrame=now;baked=cursor;hasFrame=false;
                    string brand=vendor==0x10DE?"NVIDIA":vendor==0x1002||vendor==0x1022?"AMD":vendor==0x8086?"Intel":"Autre";
                    Console.WriteLine("Capture GPU WGC/D3D11 : "+brand+" | "+adapter+" | JPEG CPU");
                }
                int result;
                var data=bitmap.LockBits(new Rectangle(0,0,bitmap.Width,bitmap.Height),ImageLockMode.ReadWrite,PixelFormat.Format24bppRgb);
                try{result=read(handle,data.Scan0,data.Stride,bitmap.Width,bitmap.Height);}
                finally{bitmap.UnlockBits(data);}
                if(result<0){Fallback("WGC frame "+result);return -1;}
                if(result==1){hasFrame=true;lastFrame=now;return 1;}
                if(!hasFrame&&now-opened>750){Fallback("aucune premiere image");return -1;}
                // Do not re-encode unchanged content except for a low-rate
                // keepalive, so the receiver's stale-frame timeout stays valid.
                if(hasFrame&&now-lastFrame>=500){lastFrame=now;return 1;}
                return 0;
            }catch(Exception e){Fallback(e.Message);return -1;}
        }
        public void Dispose(){Pause();if(module!=IntPtr.Zero){FreeLibrary(module);module=IntPtr.Zero;}}
    }
    static CapturedFrame CaptureFrame(Bitmap bitmap,Graphics graphics,Rectangle bounds,string name,bool extend,
            int width,int quality,System.Diagnostics.Stopwatch clock,MemoryStream scratch=null,bool bakedCursor=true,GpuCapture gpu=null) {
        if(!AreDpiAwarenessContextsEqual(GetThreadDpiAwarenessContext(),PerMonitorV2))DpiAware();
        var timer=System.Diagnostics.Stopwatch.StartNew();
        if(extend)CheckCaptureTarget(name,bounds);
        long captured=clock.ElapsedMilliseconds;
        int result=gpu==null?-1:gpu.Capture(bitmap,bounds,name,bakedCursor,captured);
        if(result==0){if(extend)CheckCaptureTarget(name,bounds);return null;}
        if(result<0)graphics.CopyFromScreen(bounds.Location,Point.Empty,bounds.Size);
        if(extend)CheckCaptureTarget(name,bounds);
        if(result<0&&bakedCursor)DrawCursor(graphics,bounds);
        double capture=timer.Elapsed.TotalMilliseconds;
        byte[] frame=Encode(bitmap,width,quality,scratch);
        if(frame.Length>2097152)throw new Exception("JPEG too large: lower quality");
        return new CapturedFrame {Jpeg=frame,At=captured,CaptureMs=capture,EncodeMs=timer.Elapsed.TotalMilliseconds-capture,Quality=quality};
    }
    static void DiscardCapture(ref Task<CapturedFrame> pending) {
        if(pending==null)return;
        var task=pending;pending=null;
        task.GetAwaiter().GetResult();
    }
    public static void SelfTest() {
        DpiAware();
        CheckWindow();
        CheckLatest();
        GpuCapture.SelfTest();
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
        using (var b = new Bitmap(64,32,PixelFormat.Format24bppRgb)) {
            byte[] data = Encode(b,320,65);
            if(data[0]!=255 || data[1]!=216 || data[data.Length-1]!=217)
                throw new Exception("JPEG encoding failed");
            using(var decoded=new Bitmap(new MemoryStream(data)))
                if(decoded.Width!=64||decoded.Height!=32)throw new Exception("Native JPEG dimensions changed");
            byte[] scaled=Encode(b,32,65);
            using(var decoded=new Bitmap(new MemoryStream(scaled)))
                if(decoded.Width!=32||decoded.Height!=16)throw new Exception("Scaled JPEG dimensions changed");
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
    // The saved pairing with this add-on (certificate fingerprint, then key),
    // or null: what another connection to the same add-on proves itself with.
    public static byte[] SavedPairing(string host) {
        string file=PairFile(host);
        if(!File.Exists(file))return null;
        byte[] saved=ProtectedData.Unprotect(File.ReadAllBytes(file),null,DataProtectionScope.CurrentUser);
        return saved.Length==64?saved:null;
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
    public sealed class AudioInterrupted : IOException {
        public AudioInterrupted(Exception inner):base("Connexion audio interrompue : "+inner.Message,inner){}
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
                                try{Send(tls, slots[next]);}
                                catch(IOException e){throw new AudioInterrupted(e);}
                                catch(SocketException e){throw new AudioInterrupted(e);}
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
    // What a widget may ask PortallMonitor.exe --pc-status to do: a fixed list,
    // checked again by the helper. Anything else never reaches it.
    static readonly System.Text.RegularExpressions.Regex PcCommand=new System.Text.RegularExpressions.Regex(
        @"^(media (playpause|next|previous)|volume [1-9][0-9]{0,9} [0-9]{1,3}|mute [1-9][0-9]{0,9} [01]|master [0-9]{1,3}|mastermute [01])$");
    public static bool PcCommandAllowed(string line){return line!=null&&PcCommand.IsMatch(line);}
    // Touches from the panel, which ride on the add-on's answers once the
    // connection asks for them (PD05). Set by whatever will act on them; with
    // nothing set the connection asks for PD04 and the add-on keeps none.
    public static Action<string> InputSink;
    // What a touch line may look like, again here: the add-on builds them,
    // and this is the PC's own check before anything acts on one.
    static readonly System.Text.RegularExpressions.Regex InputLine=new System.Text.RegularExpressions.Regex(
        @"^(tap [01]\.[0-9]{4} [01]\.[0-9]{4}|move [0-9]{1,9} [01]\.[0-9]{4} [01]\.[0-9]{4} -?[0-2]\.[0-9]{4} -?[0-2]\.[0-9]{4}|swipe [0-9]{1,9} (left|right) [01]\.[0-9]{4} [01]\.[0-9]{4}|view (desktop|widgets))$");
    public static bool InputAllowed(string line){return line!=null&&InputLine.IsMatch(line);}
    // What the Portall screen shows, told to the add-on (PD06) so the panel's
    // dock can offer the way across: "widgets", "desktop" or "none". Set by
    // whatever knows; read by the picture loop, which sends it when it moves.
    public static volatile string BoardView;
    // Called once the connection is up, after any pairing question: from
    // then on standard input is free for the window to talk on.
    public static Action OnConnected;
    static int ViewCode(string view){return view=="widgets"?1:view=="desktop"?2:view=="none"?3:0;}
    static void ReadInput(SslStream tls) {
        byte[] head=Read(tls,2);
        int n=(head[0]<<8)|head[1];
        if(n==0)return;
        if(n>4096)throw new IOException("Portall input too long");
        byte[] body=Read(tls,n);
        var sink=InputSink;
        if(sink==null)return;
        foreach(string line in Encoding.ASCII.GetString(body).Split('\n'))
            if(InputAllowed(line))sink(line);
    }
    // PD08: exactly one TLS reader and one TLS writer. Each reservation is
    // associated with one ordered reply, including view and standby controls.
    // The writer cannot reserve more than two frames; it captures only when
    // credit exists, instead of accumulating an unsent image queue.
    sealed class Flight {
        public int Bytes;
        public double Started;
    }
    sealed class WindowStats {
        public int Accepted,Rejected,Peak;
        public long Bytes;
        public double AckMs;
    }
    sealed class AckWindow {
        readonly object gate=new object();
        readonly Queue<Flight> queue=new Queue<Flight>();
        readonly System.Diagnostics.Stopwatch clock;
        Exception failure;
        bool stopping,active;
        WindowStats stats=new WindowStats();
        readonly int capacity;
        public AckWindow(System.Diagnostics.Stopwatch c,int limit=2){clock=c;capacity=Math.Max(2,Math.Min(4,limit));}
        void Check(){if(failure!=null)throw new IOException("PD08 receive failed",failure);if(stopping)throw new IOException("PD08 stopped");}
        void WaitFor(Func<bool> ready) {
            var deadline=System.Diagnostics.Stopwatch.StartNew();
            while(!ready()){
                Check();
                if(deadline.ElapsedMilliseconds>=6500)throw new TimeoutException("PD08 ACK timeout");
                Monitor.Wait(gate,100);
            }
            Check();
        }
        public bool Active {get{lock(gate){Check();return active;}}}
        public bool WaitCredit(){lock(gate){WaitFor(()=>!active||queue.Count<capacity);return active;}}
        public bool Reserve(int bytes,bool control) {
            lock(gate){
                Check();
                if(control&&queue.Count!=0)throw new InvalidOperationException("PD08 control requires drained window");
                if(!control&&(!active||queue.Count>=capacity))return false;
                queue.Enqueue(new Flight{Bytes=bytes,Started=clock.Elapsed.TotalMilliseconds});
                if(bytes>0)stats.Peak=Math.Max(stats.Peak,queue.Count);
                Monitor.PulseAll(gate);return true;
            }
        }
        public bool AwaitReply(){
            lock(gate){
                while(!stopping&&failure==null&&queue.Count==0)Monitor.Wait(gate);
                return !stopping&&failure==null;
            }
        }
        public void Complete(int ack){
            lock(gate){
                if(stopping)return;
                Check();
                if(queue.Count==0)throw new IOException("Unexpected PD08 ACK");
                var f=queue.Dequeue();active=ack==1;
                if(f.Bytes>0){
                    if(active){stats.Accepted++;stats.Bytes+=f.Bytes;stats.AckMs+=clock.Elapsed.TotalMilliseconds-f.Started;}
                    else stats.Rejected++;
                }
                Monitor.PulseAll(gate);
            }
        }
        public void Drain(){lock(gate){WaitFor(()=>queue.Count==0);}}
        public WindowStats TakeStats(){lock(gate){Check();var r=stats;stats=new WindowStats{Peak=queue.Count};return r;}}
        public void Fail(Exception e){lock(gate){if(!stopping)failure=e;Monitor.PulseAll(gate);}}
        public void Stop(){lock(gate){stopping=true;Monitor.PulseAll(gate);}}
    }
    static void CheckWindow() {
        var w=new AckWindow(System.Diagnostics.Stopwatch.StartNew());
        if(w.WaitCredit()||w.Reserve(100,false))throw new Exception("PD08 sent before viewer");
        w.Reserve(0,true);w.Complete(1);
        if(!w.WaitCredit()||!w.Reserve(100,false)||!w.Reserve(200,false)||w.Reserve(300,false))throw new Exception("PD08 window limit");
        w.Complete(1);
        if(!w.WaitCredit()||!w.Reserve(300,false))throw new Exception("PD08 credit");
        w.Complete(0);
        if(w.WaitCredit()||w.Reserve(400,false))throw new Exception("PD08 standby");
        w.Complete(0);w.Drain();
        var stats=w.TakeStats();
        if(stats.Accepted!=1||stats.Rejected!=2||stats.Bytes!=100||stats.Peak!=2)throw new Exception("PD08 statistics");
        w.Reserve(0,true);w.Complete(1);w.Drain();
        w.Fail(new IOException("test"));bool failed=false;try{w.WaitCredit();}catch(IOException){failed=true;}
        if(!failed)throw new Exception("PD08 failure propagation");
        w.Stop();
    }
    static void RunWindowed(TcpClient tcp,SslStream tls,Rectangle bounds,string selectedName,int fps,int width,int quality) {
        var clock=System.Diagnostics.Stopwatch.StartNew();
        var window=new AckWindow(clock);
        var reader=new Thread(()=>{
            try{
                while(window.AwaitReply()){
                    int ack=tls.ReadByte();
                    if(ack!=0&&ack!=1)throw new IOException("PD08 disconnected");
                    ReadInput(tls);
                    window.Complete(ack);
                }
            }catch(Exception e){window.Fail(e);}
        }){IsBackground=true,Name="Portall PD08 ACK"};
        reader.Start();
        Console.WriteLine("Video beta.7: protocol PD08 | window 2 | asynchronous ACK | A/V video delay 0 ms");
        double period=1000.0/fps,reportAt=clock.Elapsed.TotalMilliseconds,nextAt=0;
        double capture=0,encode=0,send=0,age=0,credit=0;
        int sent=0,discarded=0,sentView=0;
        bool paused=false;
        try{
            using(var bitmap=new Bitmap(bounds.Width,bounds.Height,PixelFormat.Format24bppRgb))
            using(var graphics=Graphics.FromImage(bitmap)){
                while(true){
                    if(!window.Active){
                        window.Drain();
                        if(!paused){Console.WriteLine("En veille : ecran secondaire ferme, capture suspendue.");paused=true;}
                        CheckCaptureTarget(selectedName,bounds);
                        window.Reserve(0,true);Send(tls,new byte[4]);window.Drain();
                        if(!window.Active){Thread.Sleep(250);continue;}
                        Console.WriteLine("Ecran secondaire actif : reprise du flux video.");
                        paused=false;window.TakeStats();
                        reportAt=clock.Elapsed.TotalMilliseconds;nextAt=reportAt;
                        capture=encode=send=age=credit=0;sent=discarded=0;
                    }
                    int view=ViewCode(BoardView);
                    if(view!=0&&view!=sentView){
                        window.Drain();
                        if(!window.Active)continue;
                        window.Reserve(0,true);Send(tls,new byte[]{0,0,0,(byte)view});window.Drain();
                        sentView=view;if(!window.Active)continue;
                    }
                    // Credit first, then a fresh capture. No old JPEG waits
                    // behind a slow ACK. Pace capture starts, not ACK replies.
                    double remaining=nextAt-clock.Elapsed.TotalMilliseconds;
                    if(remaining>0)Thread.Sleep((int)Math.Ceiling(remaining));
                    double t0=clock.Elapsed.TotalMilliseconds;
                    if(!window.WaitCredit())continue;
                    credit+=clock.Elapsed.TotalMilliseconds-t0;
                    if(ViewCode(BoardView)!=0&&ViewCode(BoardView)!=sentView)continue;
                    double start=clock.Elapsed.TotalMilliseconds;
                    nextAt=start+period;
                    var frame=CaptureFrame(bitmap,graphics,bounds,selectedName,true,width,quality,clock);
                    if(!window.Active||(ViewCode(BoardView)!=0&&ViewCode(BoardView)!=sentView)){discarded++;continue;}
                    CheckCaptureTarget(selectedName,bounds);
                    int n=frame.Jpeg.Length;
                    if(!window.Reserve(n,false)){discarded++;continue;}
                    capture+=frame.CaptureMs;encode+=frame.EncodeMs;
                    age+=clock.Elapsed.TotalMilliseconds-frame.At;
                    double sendStart=clock.Elapsed.TotalMilliseconds;
                    var head=new byte[]{(byte)(n>>24),(byte)(n>>16),(byte)(n>>8),(byte)n};
                    tls.Write(head,0,head.Length);tls.Write(frame.Jpeg,0,n);tls.Flush();
                    send+=clock.Elapsed.TotalMilliseconds-sendStart;sent++;
                    double elapsed=clock.Elapsed.TotalMilliseconds-reportAt;
                    if(elapsed>=5000&&sent>0){
                        var st=window.TakeStats();double sec=elapsed/1000;
                        Console.WriteLine(String.Format(CultureInfo.InvariantCulture,
                            "PD08 {0:F1} fps ACK | {1:F2} Mbit/s JPEG | sent {2:F1} fps | capture {3:F1} ms | encode {4:F1} ms | send {5:F1} ms | ACK RTT {6:F1} ms | age {7:F1} ms | credit wait {8:F1} ms | window {9}/2 | discarded {10} | rejected {11}",
                            st.Accepted/sec,st.Bytes*8/1e6/sec,sent/sec,capture/sent,encode/sent,send/sent,st.AckMs/Math.Max(1,st.Accepted),age/sent,credit/sent,st.Peak,discarded,st.Rejected));
                        reportAt=clock.Elapsed.TotalMilliseconds;capture=encode=send=age=credit=0;sent=discarded=0;
                    }
                }
            }
        }finally{
            window.Stop();
            try{tcp.Client.Shutdown(SocketShutdown.Both);}catch(SocketException){}catch(ObjectDisposedException){}
            reader.Join(7000);
        }
    }
    // PD09: capture/encode runs independently of the single TLS writer and
    // ACK reader. One replaceable JPEG is retained, never an unbounded FIFO.
    sealed class LatestFrame {
        readonly object gate=new object();
        bool active,stopped;
        int epoch,dropped;
        Exception failure;
        CapturedFrame latest;
        public void SetActive(bool value){
            lock(gate){
                if(active!=value){active=value;epoch++;latest=null;}
                Monitor.PulseAll(gate);
            }
        }
        public bool WaitActive(out int generation){
            lock(gate){
                while(!active&&!stopped&&failure==null)Monitor.Wait(gate);
                generation=epoch;return !stopped&&failure==null;
            }
        }
        public bool WaitCapture(out int generation,out bool watching){
            lock(gate){
                if(!active&&!stopped&&failure==null)Monitor.Wait(gate,100);
                generation=epoch;watching=active;return !stopped&&failure==null;
            }
        }
        public bool Publish(CapturedFrame frame,int generation){
            lock(gate){
                if(!active||stopped||generation!=epoch)return false;
                if(latest!=null)dropped++;
                latest=frame;Monitor.PulseAll(gate);return true;
            }
        }
        public CapturedFrame Take(){
            lock(gate){
                if(failure!=null)throw new IOException("PD09 capture failed",failure);
                if(latest==null&&active&&!stopped)Monitor.Wait(gate,20);
                if(failure!=null)throw new IOException("PD09 capture failed",failure);
                var result=latest;latest=null;return result;
            }
        }
        public int Drops(){lock(gate){int n=dropped;dropped=0;return n;}}
        public void Fail(Exception e){lock(gate){failure=e;Monitor.PulseAll(gate);}}
        public void Stop(){lock(gate){stopped=true;active=false;epoch++;latest=null;Monitor.PulseAll(gate);}}
    }
    static void CheckLatest(){
        var w=new AckWindow(System.Diagnostics.Stopwatch.StartNew(),4);
        w.Reserve(0,true);w.Complete(1);
        for(int i=0;i<4;i++)if(!w.Reserve(100,false))throw new Exception("PD09 capacity");
        if(w.Reserve(100,false))throw new Exception("PD09 overflow");
        for(int i=0;i<4;i++)w.Complete(1);
        w.Drain();w.Stop();
        var box=new LatestFrame();int gen;
        box.SetActive(true);if(!box.WaitActive(out gen))throw new Exception("PD09 activation");
        var a=new CapturedFrame{At=1};var b=new CapturedFrame{At=2};
        box.Publish(a,gen);box.Publish(b,gen);
        if(box.Take()!=b||box.Drops()!=1)throw new Exception("PD09 latest selection");
        box.SetActive(false);box.SetActive(true);
        if(box.Publish(a,gen))throw new Exception("PD09 stale generation");
        box.Stop();
    }
    static int ReadBoundedEnv(string name,int fallback,int lo,int hi){
        int n;return int.TryParse(Environment.GetEnvironmentVariable(name),out n)?Math.Max(lo,Math.Min(hi,n)):fallback;
    }
    static void PaceUntil(System.Diagnostics.Stopwatch clock,double target){
        // Keep the final sub-millisecond wait short; do not change the global
        // Windows timer resolution. Scheduling precision remains OS dependent.
        while(true){
            double remain=target-clock.Elapsed.TotalMilliseconds;
            if(remain<=0)return;
            if(remain>2)Thread.Sleep(Math.Max(1,(int)(remain-1)));
            else if(remain>0.5)Thread.Yield();
            else Thread.SpinWait(40);
        }
    }
    [DllImport("user32.dll")] static extern IntPtr LoadCursor(IntPtr instance,IntPtr name);
    static readonly int[] CursorIds={32512,32513,32514,32515,32649,32644,32645,32642,32643,32646};
    static byte[] CursorPacket(Rectangle bounds,IntPtr[] shapes) {
        var c=new CursorInfo();c.Size=Marshal.SizeOf(typeof(CursorInfo));
        if(!GetCursorInfo(ref c)||(c.Flags&1)==0||c.Cursor==IntPtr.Zero||!bounds.Contains(c.Position.X,c.Position.Y))
            return new byte[5];
        int index=Array.IndexOf(shapes,c.Cursor);
        int x=(int)((long)(c.Position.X-bounds.Left)*65535/Math.Max(1,bounds.Width-1));
        int y=(int)((long)(c.Position.Y-bounds.Top)*65535/Math.Max(1,bounds.Height-1));
        return new byte[]{(byte)(index<0?1:index+1),(byte)(x>>8),(byte)x,(byte)(y>>8),(byte)y};
    }
    sealed class CursorLink : IDisposable {
        TcpClient tcp;
        SslStream tls;
        Thread thread;
        volatile bool enabled,stopped;
        public bool Enabled {get{return enabled;}}
        public CursorLink(string host,int port,byte[] token,byte[] expectedPin,Rectangle bounds,string name,Func<bool> active){
            if(port!=7254||token==null||token.Length!=32||expectedPin==null)return;
            try{
                tcp=new TcpClient();
                if(!tcp.ConnectAsync(host,port).Wait(2000))throw new TimeoutException("Cursor connection timeout");
                tcp.NoDelay=true;tcp.SendTimeout=1000;tcp.ReceiveTimeout=2000;
                tls=new SslStream(tcp.GetStream(),false,(s,cert,chain,errors)=>{
                    if(cert==null)return false;
                    byte[] pin=Hash(cert.GetRawCertData());int diff=0;
                    for(int i=0;i<32;i++)diff|=pin[i]^expectedPin[i];
                    return diff==0;
                });
                tls.AuthenticateAsClient("Portall Display",null,SslProtocols.Tls12,false);
                Send(tls,Join(Encoding.ASCII.GetBytes("PC10"),token));
                if(tls.ReadByte()!=1)throw new IOException("Cursor capability refused");
                enabled=true;
                thread=new Thread(()=>{
                    try{
                        DpiAware();
                        IntPtr[] shapes=Array.ConvertAll(CursorIds,id=>LoadCursor(IntPtr.Zero,new IntPtr(id)));
                        var clock=System.Diagnostics.Stopwatch.StartNew();
                        byte[] last=null;
                        double lastSend=-1000,lastCheck=-1000,due=0;
                        int sent=0;double report=0;
                        while(!stopped){
                            bool watching=active();
                            double now=clock.Elapsed.TotalMilliseconds;
                            if(watching&&now-lastCheck>=100){CheckCaptureTarget(name,bounds);lastCheck=now;}
                            byte[] packet=watching?CursorPacket(bounds,shapes):new byte[5];
                            bool changed=last==null;
                            if(!changed)for(int i=0;i<5;i++)changed|=packet[i]!=last[i];
                            if(changed||now-lastSend>=250){
                                tls.Write(packet,0,5);tls.Flush();last=packet;lastSend=now;sent++;
                            }
                            if(now-report>=5000){
                                Console.WriteLine(String.Format(CultureInfo.InvariantCulture,"PC10 cursor: {0:F1} updates/s | independent TLS | active {1}",sent*1000/(now-report),watching?"yes":"no"));
                                sent=0;report=now;
                            }
                            due=now+(watching?1000.0/120:100);
                            PaceUntil(clock,due);
                        }
                    }catch(Exception e){
                        if(!stopped)Console.WriteLine("PC10 cursor fallback: "+e.Message);
                    }finally{
                        enabled=false;
                        try{tcp.Client.Shutdown(SocketShutdown.Both);}catch(Exception){}
                    }
                }){IsBackground=true,Name="Portall PC10 cursor"};
                thread.Start();
                Console.WriteLine("PC10 curseur independant : cible 120 Hz, formes standard.");
            }catch(Exception e){
                enabled=false;
                Console.WriteLine("PC10 indisponible : curseur dans JPEG. "+e.Message);
                if(tcp!=null)tcp.Close();
                if(tls!=null)tls.Dispose();
            }
        }
        public void Dispose(){
            stopped=true;enabled=false;
            if(tcp!=null)try{tcp.Close();}catch(Exception){}
            if(thread!=null)thread.Join(2500);
            if(tls!=null)tls.Dispose();
        }
    }
    static void RunLatest(TcpClient tcp,SslStream tls,Rectangle bounds,string selectedName,int fps,int width,int quality,string tag,string host,int cursorPort,byte[] cursorToken,byte[] peerPin){
        int limit=ReadBoundedEnv("PORTALL_VIDEO_WINDOW",2,2,4);
        bool adaptive=Environment.GetEnvironmentVariable("PORTALL_ADAPTIVE_JPEG")=="1";
        tcp.SendBufferSize=ReadBoundedEnv("PORTALL_TCP_BUFFER_KIB",256,64,512)*1024;
        var clock=System.Diagnostics.Stopwatch.StartNew();
        var window=new AckWindow(clock,limit);
        var mailbox=new LatestFrame();
        var cursor=new CursorLink(host,cursorPort,cursorToken,peerPin,bounds,selectedName,()=>window.Active);
        int currentQuality=quality;
        double period=1000.0/fps;
        var producer=new Thread(()=>{
            try{
                DpiAware();
                using(var bitmap=new Bitmap(bounds.Width,bounds.Height,PixelFormat.Format24bppRgb))
                using(var graphics=Graphics.FromImage(bitmap))
                using(var scratch=new MemoryStream(256*1024))
                using(var gpu=new GpuCapture(Environment.GetEnvironmentVariable("PORTALL_CAPTURE_MODE")??"auto")){
                    double due=0;int generation;bool watching;
                    while(mailbox.WaitCapture(out generation,out watching)){
                        if(!watching){gpu.Pause();due=0;continue;}
                        PaceUntil(clock,due);
                        int view=ViewCode(BoardView);
                        double start=clock.Elapsed.TotalMilliseconds;
                        var frame=CaptureFrame(bitmap,graphics,bounds,selectedName,true,width,Volatile.Read(ref currentQuality),clock,scratch,!cursor.Enabled,gpu);
                        due=start+period;
                        if(frame==null)continue;
                        frame.View=view;
                        if(view==ViewCode(BoardView))mailbox.Publish(frame,generation);
                    }
                }
            }catch(Exception e){mailbox.Fail(e);window.Fail(e);}
        }){IsBackground=true,Name="Portall PD09 capture"};
        var reader=new Thread(()=>{
            try{
                while(window.AwaitReply()){
                    int ack=tls.ReadByte();
                    if(ack!=0&&ack!=1)throw new IOException("PD09 disconnected");
                    ReadInput(tls);
                    if(ack==0)mailbox.SetActive(false);
                    window.Complete(ack);
                }
            }catch(Exception e){window.Fail(e);mailbox.Stop();}
        }){IsBackground=true,Name="Portall PD09 ACK"};
        producer.Start();reader.Start();
        Console.WriteLine("Video beta.10: protocol "+tag+" | window "+limit+" | latest JPEG | TCP send buffer "+tcp.SendBufferSize/1024+" KiB | adaptive JPEG "+(adaptive?"ON":"OFF"));
        double reportAt=clock.Elapsed.TotalMilliseconds,send=0,capture=0,encode=0,age=0,credit=0;
        int sent=0,stale=0,sentView=0;
        bool paused=false;
        try{
            while(true){
                if(!window.Active){
                    mailbox.SetActive(false);
                    window.Drain();
                    if(!paused){Console.WriteLine("En veille : ecran secondaire ferme, capture suspendue.");paused=true;}
                    CheckCaptureTarget(selectedName,bounds);
                    window.Reserve(0,true);Send(tls,new byte[4]);window.Drain();
                    if(!window.Active){Thread.Sleep(250);continue;}
                    Console.WriteLine("Ecran secondaire actif : reprise du flux video.");
                    paused=false;window.TakeStats();mailbox.Drops();
                    reportAt=clock.Elapsed.TotalMilliseconds;send=capture=encode=age=credit=0;sent=stale=0;
                }
                int view=ViewCode(BoardView);
                if(view!=0&&view!=sentView){
                    mailbox.SetActive(false);window.Drain();
                    if(!window.Active)continue;
                    window.Reserve(0,true);Send(tls,new byte[]{0,0,0,(byte)view});window.Drain();
                    sentView=view;if(!window.Active)continue;
                }
                mailbox.SetActive(true);
                double waitStart=clock.Elapsed.TotalMilliseconds;
                if(!window.WaitCredit()){mailbox.SetActive(false);continue;}
                credit+=clock.Elapsed.TotalMilliseconds-waitStart;
                var frame=mailbox.Take();
                if(frame==null)continue;
                if(!window.Active||frame.View!=ViewCode(BoardView)||
                   (frame.View!=0&&frame.View!=sentView)||
                   clock.ElapsedMilliseconds-frame.At>Math.Max(50,period*2.5)){stale++;continue;}
                CheckCaptureTarget(selectedName,bounds);
                int n=frame.Jpeg.Length;
                if(!window.Reserve(n,false)){stale++;continue;}
                age+=clock.Elapsed.TotalMilliseconds-frame.At;
                capture+=frame.CaptureMs;encode+=frame.EncodeMs;
                double t=clock.Elapsed.TotalMilliseconds;
                byte[] header={(byte)(n>>24),(byte)(n>>16),(byte)(n>>8),(byte)n};
                tls.Write(header,0,header.Length);tls.Write(frame.Jpeg,0,n);tls.Flush();
                send+=clock.Elapsed.TotalMilliseconds-t;sent++;
                double elapsed=clock.Elapsed.TotalMilliseconds-reportAt;
                if(elapsed>=5000&&sent>0){
                    var st=window.TakeStats();int replaced=mailbox.Drops();double sec=elapsed/1000;
                    Console.WriteLine(String.Format(CultureInfo.InvariantCulture,
                        tag+" {0:F1} fps ACK | {1:F2} Mbit/s JPEG | sent {2:F1} fps | capture {3:F1} ms | encode {4:F1} ms | send {5:F1} ms | ACK RTT {6:F1} ms | age {7:F1} ms | credit wait {8:F1} ms | window {9}/{10} | replaced {11} | stale {12} | rejected {13} | quality {14}",
                        st.Accepted/sec,st.Bytes*8/1e6/sec,sent/sec,capture/sent,encode/sent,send/sent,st.AckMs/Math.Max(1,st.Accepted),age/sent,credit/sent,st.Peak,limit,replaced,stale,st.Rejected,frame.Quality));
                    // Optional slow feedback: never exceed the configured
                    // quality, never reduce below min(configured,35).
                    if(adaptive){
                        int q=Volatile.Read(ref currentQuality);
                        if((send+credit)/sent>period*0.7||replaced>sent/3)
                            q=Math.Max(Math.Min(quality,35),q-5);
                        else if((send+credit)/sent<period*0.25&&replaced<Math.Max(2,sent/10))
                            q=Math.Min(quality,q+2);
                        Volatile.Write(ref currentQuality,q);
                    }
                    reportAt=clock.Elapsed.TotalMilliseconds;send=capture=encode=age=credit=0;sent=stale=0;
                }
            }
        }finally{
            cursor.Dispose();mailbox.Stop();window.Stop();
            try{tcp.Client.Shutdown(SocketShutdown.Both);}catch(SocketException){}catch(ObjectDisposedException){}
            producer.Join(3000);reader.Join(7000);
        }
    }
    public static string SpeedTest(string host){
        byte[] saved=SavedPairing(host);
        if(saved==null)throw new IOException("Appairez Portall avant le test de debit.");
        using(var tcp=new TcpClient()){
            if(!tcp.ConnectAsync(host,7251).Wait(5000))throw new TimeoutException("Connection timeout");
            tcp.NoDelay=true;tcp.SendBufferSize=256*1024;tcp.SendTimeout=10000;tcp.ReceiveTimeout=35000;
            using(var tls=new SslStream(tcp.GetStream(),false,(s,cert,chain,errors)=>{
                if(cert==null)return false;
                byte[] pin=Hash(cert.GetRawCertData());int diff=0;
                for(int i=0;i<32;i++)diff|=pin[i]^saved[i];return diff==0;
            })){
                tls.AuthenticateAsClient("Portall Display",null,SslProtocols.Tls12,false);
                byte[] key=new byte[32];Buffer.BlockCopy(saved,32,key,0,32);
                Send(tls,Join(Encoding.ASCII.GetBytes("PT09R"),key));
                if(tls.ReadByte()!=1)throw new IOException("Test refuse : beta.8 et appairage requis.");
                byte[] block=new byte[65536];using(var rng=RandomNumberGenerator.Create())rng.GetBytes(block);
                var timer=System.Diagnostics.Stopwatch.StartNew();
                for(int i=0;i<128;i++){
                    if(timer.ElapsedMilliseconds>30000)throw new TimeoutException("Speedtest timeout");
                    tls.Write(block,0,block.Length);
                }
                tls.Flush();byte[] reply=Read(tls,4);
                uint ms=((uint)reply[0]<<24)|((uint)reply[1]<<16)|((uint)reply[2]<<8)|reply[3];
                if(ms==0||ms>31000)throw new IOException("Invalid speedtest reply");
                return String.Format(CultureInfo.InvariantCulture,"Speedtest PC -> add-on TLS : {0:F2} Mbit/s serveur | {1:F2} Mbit/s aller-retour | 8 MiB | TCP buffer {2} KiB",
                    8.0*1024*1024*8/ms/1000,8.0*1024*1024*8/Math.Max(0.001,timer.Elapsed.TotalSeconds)/1e6,tcp.SendBufferSize/1024);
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
        // Touches and the screen's view first; an add-on from before them
        // closes the connection without a word, and is asked again the next
        // older way: PD06, then PD05 (touches only), then PD04.
        bool useWindow=extend&&SyncOffset()>=0&&Environment.GetEnvironmentVariable("PORTALL_ASYNC_ACK")!="0";
        bool latest=useWindow&&Environment.GetEnvironmentVariable("PORTALL_LATEST_JPEG")!="0";
        bool independent=latest&&Environment.GetEnvironmentVariable("PORTALL_CURSOR_STREAM")!="0";
        string[] tags=!extend?new[]{"PD02"}:InputSink!=null?
            (independent?new[]{"PD10","PD09","PD08","PD07","PD06","PD05","PD04"}:latest?new[]{"PD09","PD08","PD07","PD06","PD05","PD04"}:useWindow?new[]{"PD08","PD07","PD06","PD05","PD04"}:new[]{"PD07","PD06","PD05","PD04"}):
            (independent?new[]{"PD10","PD09","PD08","PD07","PD04"}:latest?new[]{"PD09","PD08","PD07","PD04"}:useWindow?new[]{"PD08","PD07","PD04"}:new[]{"PD07","PD04"});
        for(int attempt=0;attempt<tags.Length;attempt++) {
        string tag=tags[attempt];
        bool events=tag=="PD10"||tag=="PD09"||tag=="PD08"||tag=="PD07"||tag=="PD06"||tag=="PD05", views=tag=="PD10"||tag=="PD09"||tag=="PD08"||tag=="PD07"||tag=="PD06";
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
                    Send(tls,Join(Encoding.ASCII.GetBytes(tag+"R"),key));
                    int answer;
                    try{answer=tls.ReadByte();}catch(IOException){if(!events)throw;answer=-1;}
                    if(answer==-1&&events){OldAddon();continue;}
                    if(answer!=1)throw new Exception("Pairing rejected; use -ForgetPairing");
                } else {
                    byte[] nonce=new byte[32];
                    using(var rng=RandomNumberGenerator.Create())rng.GetBytes(nonce);
                    Send(tls,Join(Encoding.ASCII.GetBytes(tag+"P"),Hash(nonce)));
                    byte[] remote;
                    try{remote=Read(tls,32);}catch(IOException){if(!events)throw;OldAddon();continue;}
                    Send(tls,nonce);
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
                if(fps<1||fps>60||width<320||width>1920||quality<20||quality>90)
                    throw new ArgumentException("Invalid display settings");
                if(extend) {
                    byte[] geometry=Read(tls,4);
                    int nativeW=((int)geometry[0]<<8)|geometry[1],nativeH=((int)geometry[2]<<8)|geometry[3];
                    var fitted=FitPanel(selectedName,nativeW,nativeH);
                    bounds=fitted.Bounds;
                    if(ValidNativeSize(nativeW,nativeH))width=Math.Min(width,nativeW);
                }
                int cursorPort=0;byte[] cursorToken=null;
                if(tag=="PD10"){byte[] cp=Read(tls,2);cursorPort=(cp[0]<<8)|cp[1];cursorToken=Read(tls,32);}
                tcp.ReceiveTimeout=6000;
                Console.WriteLine("Connected. "+fps+" fps / "+width+" px / JPEG "+quality+". Ctrl+C to stop.");
                if(events)Console.WriteLine("Touchers de l'ecran : ils pilotent les widgets.");
                int sentView=0;
                var connected=OnConnected;
                if(connected!=null)connected();
                if(tag=="PD10"||tag=="PD09"){RunLatest(tcp,tls,bounds,selectedName,fps,width,quality,tag,host,cursorPort,cursorToken,peerPin);return;}
                if(tag=="PD08"){RunWindowed(tcp,tls,bounds,selectedName,fps,width,quality);return;}
                var stats=System.Diagnostics.Stopwatch.StartNew();
                var videoClock=System.Diagnostics.Stopwatch.StartNew();
                byte[] lastVideo=null;
                int videoDelay=extend ? Math.Max(0,-SyncOffset()) : 0;
                var history=new Queue<KeyValuePair<long,byte[]>>();
                bool allowed=!extend, paused=false;
                int count=0,discarded=0; long bytes=0;
                double capMs=0,encMs=0,sendMs=0,ackMs=0,ageMs=0,waitMs=0;
                double period=1000.0/fps;
                bool pipeline=extend&&fps>=30&&videoDelay==0&&Environment.GetEnvironmentVariable("PORTALL_VIDEO_PIPELINE")!="0";
                Console.WriteLine("Video beta.7: legacy pipeline "+(pipeline?"ON":"OFF")+" | protocol "+tag+" | A/V video delay "+videoDelay+" ms");
                Task<CapturedFrame> pending=null;
                using(var bitmap=new Bitmap(bounds.Width,bounds.Height,PixelFormat.Format24bppRgb))
                using(var graphics=Graphics.FromImage(bitmap)) {
                    try { while(true) {
                        if(extend&&!allowed) {
                            DiscardCapture(ref pending);
                            history.Clear();lastVideo=null;
                            if(!paused){Console.WriteLine("En veille : ecran secondaire ferme, capture suspendue.");paused=true;}
                            var current=FindPortall();
                            if(current==null||current.DeviceName!=selectedName||current.Bounds!=bounds)
                                throw new InvalidOperationException("Portall monitor changed during standby; reconnect.");
                            Send(tls,new byte[4]);
                            int demand=tls.ReadByte();
                            if(demand!=0&&demand!=1)throw new IOException("Portall control disconnected");
                            if(events)ReadInput(tls);
                            allowed=demand==1;
                            if(!allowed){Thread.Sleep(500);continue;}
                            Console.WriteLine("Ecran secondaire actif : reprise du flux video.");
                            paused=false;stats.Restart();count=0;bytes=0;discarded=0;capMs=encMs=sendMs=ackMs=ageMs=waitMs=0;
                        }
                        if(views&&ViewCode(BoardView)!=0&&ViewCode(BoardView)!=sentView) {
                            int code=ViewCode(BoardView);
                            DiscardCapture(ref pending);
                            history.Clear();lastVideo=null;
                            Send(tls,new byte[]{0,0,0,(byte)code});
                            int said=tls.ReadByte();
                            if(said!=0&&said!=1)throw new IOException("Portall control disconnected");
                            ReadInput(tls);
                            sentView=code;
                            allowed=said==1;
                            if(!allowed)continue;
                        }
                        var timer=System.Diagnostics.Stopwatch.StartNew();
                        CapturedFrame next;
                        if(pending!=null) {
                            var work=pending;pending=null;
                            next=work.GetAwaiter().GetResult();
                            // Never send an old prefetched image after a slow ACK.
                            if(videoClock.ElapsedMilliseconds-next.At>Math.Max(50,period*2)) {
                                discarded++;
                                next=CaptureFrame(bitmap,graphics,bounds,selectedName,extend,width,quality,videoClock);
                            }
                        } else next=CaptureFrame(bitmap,graphics,bounds,selectedName,extend,width,quality,videoClock);
                        capMs+=next.CaptureMs;encMs+=next.EncodeMs;
                        if(extend)CheckCaptureTarget(selectedName,bounds);
                        long captured=next.At;
                        byte[] frame=next.Jpeg;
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
                        ageMs+=videoClock.ElapsedMilliseconds-captured;
                        // At most one private prefetched JPEG. Only this loop owns TLS.
                        // No protocol-level extra in-flight frames, no growing queue.
                        if(pipeline)pending=Task.Factory.StartNew(()=>CaptureFrame(bitmap,graphics,bounds,selectedName,true,width,quality,videoClock),
                            CancellationToken.None,TaskCreationOptions.None,TaskScheduler.Default);
                        double tSend=timer.Elapsed.TotalMilliseconds;
                        tls.Write(header,0,header.Length);
                        tls.Write(frame,0,frame.Length); tls.Flush();
                        double tAck=timer.Elapsed.TotalMilliseconds;
                        int ack=tls.ReadByte();
                        if(ack!=1&&!(extend&&ack==0))throw new IOException("Frame rejected or disconnected");
                        if(events)ReadInput(tls);
                        allowed=ack==1;
                        sendMs+=tAck-tSend;ackMs+=timer.Elapsed.TotalMilliseconds-tAck;
                        if(!allowed)DiscardCapture(ref pending);
                        count++;bytes+=frame.Length;
                        if(stats.ElapsedMilliseconds>=5000) {
                            double sec=stats.Elapsed.TotalSeconds;
                            Console.WriteLine(String.Format(CultureInfo.InvariantCulture,"{0:F1} fps | {1:F2} Mbit/s JPEG | capture {2:F1} ms | encode {3:F1} ms | send {4:F1} ms | ACK/input {5:F1} ms | age {6:F1} ms | pace {7:F1} ms | stale {8}",count/sec,bytes*8/1e6/sec,capMs/count,encMs/count,sendMs/count,ackMs/count,ageMs/count,waitMs/count,discarded));
                            stats.Restart();count=0;bytes=0;discarded=0;capMs=encMs=sendMs=ackMs=ageMs=waitMs=0;
                        }
                        int delay=(int)Math.Max(0,period-timer.Elapsed.TotalMilliseconds);
                        if(delay>0){double before=timer.Elapsed.TotalMilliseconds;Thread.Sleep(delay);waitMs+=timer.Elapsed.TotalMilliseconds-before;}
                    } } finally {
                        // Join the capture before disposing its Bitmap and Graphics.
                        if(pending!=null)try{DiscardCapture(ref pending);}catch(Exception){}
                    }
                }
            }
        }
        }
    }
    static void OldAddon() {
        Console.WriteLine("L'add-on Portall est plus ancien que ce client : mettez-le a jour. L'image continue, sans les touchers de l'ecran ou sans son bouton Bureau.");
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
