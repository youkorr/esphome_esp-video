using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Runtime.CompilerServices;
using System.Runtime.InteropServices;
using System.Globalization;
using System.Windows.Forms;
using System.Threading;

// Input stays in the normal, unelevated GUI process. Windows itself promotes
// native touch to mouse input for applications without touch support.
internal sealed class DesktopTouch : IDisposable {
    [StructLayout(LayoutKind.Sequential)] struct P { public int X,Y; }
    [StructLayout(LayoutKind.Sequential)] struct R { public int Left,Top,Right,Bottom; }
    [StructLayout(LayoutKind.Sequential)] struct PointerInfo {
        public uint Type,Id,Frame,Flags;
        public IntPtr Source,Window;
        public P Pixel,Himetric,PixelRaw,HimetricRaw;
        public uint Time,History;
        public int InputData;
        public uint KeyStates;
        public ulong PerformanceCount;
        public uint ButtonChange;
    }
    [StructLayout(LayoutKind.Sequential)] struct TouchInfo {
        public PointerInfo Pointer;
        public uint Flags,Mask;
        public R Contact,ContactRaw;
        public uint Orientation,Pressure;
    }
    [DllImport("user32.dll",SetLastError=true)]
    [return:MarshalAs(UnmanagedType.Bool)] static extern bool InitializeTouchInjection(uint count,uint feedback);
    [DllImport("user32.dll",SetLastError=true)]
    [return:MarshalAs(UnmanagedType.Bool)] static extern bool InjectTouchInput(uint count,ref TouchInfo contact);
    [StructLayout(LayoutKind.Sequential)] struct MouseInfo {
        public int X,Y; public uint Data,Flags,Time; public UIntPtr Extra;
    }
    [StructLayout(LayoutKind.Sequential)] struct MouseInput {
        public uint Type; public MouseInfo Mouse;
    }
    [DllImport("user32.dll",SetLastError=true)]
    static extern uint SendInput(uint count,[In] MouseInput[] input,int size);
    [DllImport("user32.dll")] static extern int GetSystemMetrics(int index);
    [DllImport("user32.dll")] static extern short GetAsyncKeyState(int key);
    const uint MouseMove=1,LeftDown=2,LeftUp=4,Wheel=0x800,HWheel=0x1000,Absolute=0x8000,VirtualDesk=0x4000;
    const uint Down=0x10000,Update=0x20000,Up=0x40000,InRange=2,InContact=4,Canceled=0x8000;
    static bool initialized;
    readonly Rectangle target;
    readonly Action<string> log;
    readonly System.Windows.Forms.Timer release=new System.Windows.Forms.Timer{Interval=180};
    bool down,failed,mouseReported,targetReported;
    string mouseGesture;
    double wheelX,wheelY;
    string gesture;
    Point last;
    double x,y;
    internal DesktopTouch(Rectangle expected,Action<string> logger) {
        target=expected;log=logger;release.Tick+=(s,e)=>End(false);
    }
    internal static bool Map(Rectangle bounds,double x,double y,out Point p) {
        p=Point.Empty;
        if(bounds.Width<=0||bounds.Height<=0||Double.IsNaN(x)||Double.IsNaN(y)||x<0||x>1||y<0||y>1)return false;
        p=new Point(bounds.Left+Math.Min(bounds.Width-1,(int)(x*bounds.Width)),bounds.Top+Math.Min(bounds.Height-1,(int)(y*bounds.Height)));
        return bounds.Contains(p);
    }
    internal static bool AbsolutePoint(Rectangle desktop,Point point,out Point absolute){
        absolute=Point.Empty;
        if(!desktop.Contains(point)||desktop.Width<=0||desktop.Height<=0||desktop.Width>65536||desktop.Height>65536)return false;
        // Center of the pixel's normalized interval, including negative origins.
        absolute=new Point((int)(((long)(point.X-desktop.X)*65536+32768)/desktop.Width),
                           (int)(((long)(point.Y-desktop.Y)*65536+32768)/desktop.Height));
        return true;
    }
    internal static bool SelfTest(){
        Point p;var b=new Rectangle(-1280,0,1280,800);
        var desktop=new Rectangle(-1280,0,3200,1080);
        return (IntPtr.Size!=8||(Marshal.SizeOf(typeof(TouchInfo))==144&&Marshal.SizeOf(typeof(MouseInput))==40))&&
            AbsolutePoint(desktop,new Point(-1280,0),out p)&&p.X>=0&&p.X<32&&
            AbsolutePoint(desktop,new Point(-1,799),out p)&&p.X<26215&&p.X>26180&&
            !AbsolutePoint(desktop,new Point(-1281,0),out p)&&
            Map(b,0,0,out p)&&p==new Point(-1280,0)&&Map(b,1,1,out p)&&p==new Point(-1,799)&&
            !Map(b,-.01,0,out p)&&!Map(b,0,1.01,out p)&&!Map(b,Double.NaN,0,out p)&&
            !Map(Rectangle.Empty,.5,.5,out p);
    }
    bool TargetLive(){return target!=Rectangle.Empty&&PortallDisplay.PortallBounds()==target;}
    bool CheckTarget(){
        if(TargetLive()){targetReported=false;return true;}
        if(!targetReported&&log!=null)log("Tactile Windows : moniteur Portall absent ou geometrie modifiee. Reconnectez le flux.");
        targetReported=true;return false;
    }
    void Error(int error){
        if(!failed&&log!=null)log("Tactile Windows : injection interrompue ("+error+"). Reconnectez Portall pour reessayer.");
        failed=true;
    }
    bool Frame(uint flags,Point point){
        // Recheck the independent PTL0001 display, not a cached ordinal or
        // the primary screen, before every contact frame.
        if(!TargetLive()||!target.Contains(point))return false;
        if(!initialized){
            if(!InitializeTouchInjection(1,3)){Error(Marshal.GetLastWin32Error());return false;}
            initialized=true;
        }
        var touch=new TouchInfo{
            Pointer=new PointerInfo{Type=2,Id=1,Flags=flags,Pixel=new P{X=point.X,Y=point.Y}},
            Mask=7,Contact=new R{Left=point.X,Top=point.Y,Right=point.X+1,Bottom=point.Y+1},
            Orientation=90,Pressure=512
        };
        for(int i=0;i<3;i++){
            if(!TargetLive())return false;
            if(InjectTouchInput(1,ref touch))return true;
            int error=Marshal.GetLastWin32Error();
            if(error==21&&i<2){Thread.Sleep(1);continue;}
            Error(error);return false;
        }
        return false;
    }
    void End(bool cancel){
        release.Stop();
        if(down){
            down=false;
            // Windows cancels existing contacts on display topology changes.
            // Never send an UP to coordinates that now belong to another screen.
            if(TargetLive()&&!Frame(Up|(cancel?Canceled:0),last))Frame(Up|Canceled,last);
        }
        gesture=null;
    }
    internal void Cancel(){End(true);mouseGesture=null;wheelX=wheelY=0;}
    internal void Handle(string line){
        if(failed||!CheckTarget()){Cancel();return;}
        string[] f=line.Split(' ');
        Point p;var inv=CultureInfo.InvariantCulture;
        if(f[0]=="tap"&&f.Length==3){
            Cancel();
            if(!Map(target,double.Parse(f[1],inv),double.Parse(f[2],inv),out p))return;
            if(Frame(Down|InRange|InContact,p)){
                down=true;last=p;Thread.Sleep(8);
                Frame(Update|InRange|InContact,p);Thread.Sleep(8);End(false);
            }
            return;
        }
        if(f[0]!="move"||f.Length!=6)return;
        if(gesture!=f[1]){
            End(false);gesture=f[1];
            x=double.Parse(f[2],inv);y=double.Parse(f[3],inv);
            if(!Map(target,x,y,out last)){gesture=null;return;}
        }
        x=Math.Max(0,Math.Min(1,x+double.Parse(f[4],inv)));
        y=Math.Max(0,Math.Min(1,y+double.Parse(f[5],inv)));
        if(!Map(target,x,y,out p))return;
        if(!down){
            // The browser reports wheel-derived movement, not raw contacts.
            // Start a synthetic single-finger swipe only after real movement.
            if(Math.Abs(p.X-last.X)+Math.Abs(p.Y-last.Y)<6){release.Stop();release.Start();return;}
            if(!Frame(Down|InRange|InContact,last)){Cancel();return;}
            down=true;Thread.Sleep(8);
        }
        if(p!=last){
            if(!Frame(Update|InRange|InContact,p)){Cancel();return;}
            last=p;
        }
        release.Stop();release.Start();
    }
    MouseInput Mouse(Point absolute,uint flags,int data){
        return new MouseInput{Type=0,Mouse=new MouseInfo{X=absolute.X,Y=absolute.Y,Flags=flags,Data=unchecked((uint)data)}};
    }
    bool SendMouse(Point point,uint flag,int data){
        if(!CheckTarget()||!target.Contains(point))return false;
        // Don't interfere with a physical mouse button being held.
        if((GetAsyncKeyState(1)&0x8000)!=0||(GetAsyncKeyState(2)&0x8000)!=0)return false;
        var desktop=new Rectangle(GetSystemMetrics(76),GetSystemMetrics(77),GetSystemMetrics(78),GetSystemMetrics(79));
        Point absolute;
        if(!AbsolutePoint(desktop,point,out absolute)||!CheckTarget())return false;
        MouseInput[] events=flag==LeftDown
            ?new[]{Mouse(absolute,MouseMove|Absolute|VirtualDesk,0),Mouse(absolute,LeftDown,0),Mouse(absolute,LeftUp,0)}
            :new[]{Mouse(absolute,MouseMove|Absolute|VirtualDesk,0),Mouse(absolute,flag,data)};
        uint sent=SendInput((uint)events.Length,events,Marshal.SizeOf(typeof(MouseInput)));
        if(sent!=(uint)events.Length){
            int error=Marshal.GetLastWin32Error();
            if(flag==LeftDown&&sent==2)SendInput(1,new[]{Mouse(absolute,LeftUp,0)},Marshal.SizeOf(typeof(MouseInput)));
            if(!mouseReported&&log!=null)log("Tactile Windows : SendInput refuse ("+error+"). Applications admin non prises en charge.");
            mouseReported=true;return false;
        }
        if(!mouseReported&&log!=null)log("Tactile Windows : evenement souris transmis sur Portall ("+point.X+", "+point.Y+").");
        mouseReported=true;return true;
    }
    internal void HandleMouse(string line){
        if(!CheckTarget())return;
        var f=line.Split(' ');var inv=CultureInfo.InvariantCulture;Point p;
        if(f[0]=="tap"&&f.Length==3){
            mouseGesture=null;wheelX=wheelY=0;
            if(Map(target,double.Parse(f[1],inv),double.Parse(f[2],inv),out p))SendMouse(p,LeftDown,0);
        }else if(f[0]=="move"&&f.Length==6&&Map(target,double.Parse(f[2],inv),double.Parse(f[3],inv),out p)){
            if(mouseGesture!=f[1]){mouseGesture=f[1];wheelX=wheelY=0;}
            wheelX-=double.Parse(f[4],inv)*target.Width*3;
            wheelY+=double.Parse(f[5],inv)*target.Height*3;
            int dx=(int)Math.Max(-1200,Math.Min(1200,Math.Truncate(wheelX/120)*120));
            int dy=(int)Math.Max(-1200,Math.Min(1200,Math.Truncate(wheelY/120)*120));
            if(dy!=0){SendMouse(p,Wheel,dy);wheelY-=dy;}
            if(dx!=0){SendMouse(p,HWheel,dx);wheelX-=dx;}
        }
    }
    public void Dispose(){Cancel();release.Dispose();}
}

internal sealed class PortallApp : Form {
    readonly TextBox host=new TextBox {Text="192.168.1.30",Width=180};
    readonly Button connect=new Button {Text="Connecter",AutoSize=true};
    readonly Button stop=new Button {Text="Deconnecter",AutoSize=true,Enabled=false};
    readonly Button settings=new Button {Text="Parametres d'affichage",AutoSize=true};
    readonly Button audioButton=new Button {Text="Tester le son",AutoSize=true,Enabled=false};
    readonly Button appAudio = new Button {Text="Son d’une application",AutoSize=true,Enabled=false};
    readonly Button endpoint=new Button {Text="Sortie Portall Audio",AutoSize=true,Enabled=false};
    readonly Button widgetsButton=new Button {Text="Widgets",AutoSize=true};
    WidgetBoard widgets;
    WidgetEditorForm widgetEditor;
    readonly NumericUpDown avOffset=new NumericUpDown {Minimum=-500,Maximum=500,Increment=20,Width=65};
    readonly CheckBox videoPipeline=new CheckBox {Text="Pipeline video (PD07)",Checked=true,AutoSize=true};
    readonly CheckBox asyncAck=new CheckBox {Text="ACK asynchrone",Checked=true,AutoSize=true};
    readonly CheckBox latestJpeg=new CheckBox {Text="Dernier JPEG",Checked=true,AutoSize=true};
    readonly CheckBox independentCursor=new CheckBox {Text="Curseur independant (PD10)",Checked=true,AutoSize=true};
    readonly CheckBox desktopTouch=new CheckBox {Text="Tactile Windows (Portall uniquement)",Checked=false,AutoSize=true};
    DesktopTouch touchInput;
    readonly ComboBox touchMode=new ComboBox {DropDownStyle=ComboBoxStyle.DropDownList,Width=155};
    bool touchEventReported,touchBlockedReported;
    readonly ComboBox captureMode=new ComboBox {DropDownStyle=ComboBoxStyle.DropDownList,Width=170};
    readonly NumericUpDown videoWindow=new NumericUpDown {Minimum=2,Maximum=4,Value=2,Width=48};
    readonly NumericUpDown tcpBuffer=new NumericUpDown {Minimum=64,Maximum=512,Increment=64,Value=256,Width=60};
    readonly CheckBox adaptiveJpeg=new CheckBox {Text="JPEG adaptatif",AutoSize=true};
    readonly Button speedTest=new Button {Text="Debit PC -> HA",AutoSize=true};
    bool testingSpeed;
    readonly CheckBox forget=new CheckBox {Text="Nouvel appairage",AutoSize=true};
    readonly TextBox log=new TextBox {Multiline=true,ReadOnly=true,ScrollBars=ScrollBars.Vertical,Dock=DockStyle.Fill};
    Process worker, audioTest;
    bool videoActive;
    readonly NotifyIcon tray=new NotifyIcon();
    readonly ToolStripMenuItem trayConnect=new ToolStripMenuItem("Connecter");
    readonly ToolStripMenuItem trayDisconnect=new ToolStripMenuItem("Deconnecter");
    PortallApp() {
        Text="Portall Display 4.72.25-beta.12-preview.2"; Icon=Icon.ExtractAssociatedIcon(Application.ExecutablePath); Size=new Size(650,380); MinimumSize=new Size(540,300); StartPosition=FormStartPosition.CenterScreen;
        var top=new FlowLayoutPanel {Dock=DockStyle.Top,AutoSize=true,Padding=new Padding(8)};
        top.Controls.Add(new Label {Text="Serveur Portall",AutoSize=true,Margin=new Padding(3,8,3,3)});
        top.Controls.Add(host);top.Controls.Add(connect);top.Controls.Add(stop);top.Controls.Add(widgetsButton);top.Controls.Add(settings);top.Controls.Add(audioButton);top.Controls.Add(appAudio);top.Controls.Add(endpoint);top.Controls.Add(forget);
        top.Controls.Add(new Label {Text="Decalage A/V (ms)",AutoSize=true});
        top.Controls.Add(avOffset);top.Controls.Add(videoPipeline);top.Controls.Add(asyncAck);top.Controls.Add(latestJpeg);top.Controls.Add(independentCursor);
        captureMode.Items.AddRange(new object[]{"Auto (GPU / GDI)","CPU (GDI)","GPU (WGC / D3D11)"});captureMode.SelectedIndex=0;
        top.Controls.Add(new Label {Text="Capture",AutoSize=true});top.Controls.Add(captureMode);
        top.Controls.Add(new Label {Text="Fenetre",AutoSize=true});top.Controls.Add(videoWindow);
        top.Controls.Add(new Label {Text="TCP KiB",AutoSize=true});top.Controls.Add(tcpBuffer);
        top.Controls.Add(adaptiveJpeg);top.Controls.Add(speedTest);top.Controls.Add(desktopTouch);
        touchMode.Items.AddRange(new object[]{"Souris compatible","Tactile natif (test)"});touchMode.SelectedIndex=0;
        top.Controls.Add(touchMode);
        desktopTouch.CheckedChanged+=(s,e)=>{
            if(touchInput!=null)touchInput.Cancel();
            touchEventReported=touchBlockedReported=false;
            log.AppendText("Tactile Windows : "+(desktopTouch.Checked?"active - "+touchMode.Text:"desactive")+"\r\n");
        };
        touchMode.SelectedIndexChanged+=(s,e)=>{
            if(touchInput!=null)touchInput.Cancel();
            touchEventReported=touchBlockedReported=false;
        };
        speedTest.Click+=(s,e)=>RunSpeedTest();
        Controls.Add(log);Controls.Add(top);
        connect.Click+=(s,e)=>StartConnection();stop.Click+=(s,e)=>Disconnect();
        audioButton.Click+=(s,e)=>StartAudio(0);
        endpoint.Click+=(s,e)=>StartAudio(-1);
        appAudio.Click+=(s,e)=>{
            if(audioTest!=null){StopAudioTest();return;}
            using(var dialog=new Form {Text="Choisir une application",Width=420,Height=320,StartPosition=FormStartPosition.CenterParent})
            using(var list=new ListBox {Dock=DockStyle.Fill})
            using(var ok=new Button {Text="Transmettre le son",Dock=DockStyle.Bottom,DialogResult=DialogResult.OK}) {
                foreach(var choice in AppChoices())list.Items.Add(choice);
                // What is playing now is the likely answer: offer it ready.
                if(list.Items.Count>0&&((AppChoice)list.Items[0]).Playing)list.SelectedIndex=0;
                list.DoubleClick+=(s2,e2)=>{if(list.SelectedItem!=null)dialog.DialogResult=DialogResult.OK;};
                dialog.Controls.Add(list);dialog.Controls.Add(ok);dialog.AcceptButton=ok;
                if(dialog.ShowDialog(this)==DialogResult.OK && list.SelectedItem!=null)
                    StartAudio(((AppChoice)list.SelectedItem).Pid);
            }
        };
        settings.Click+=(s,e)=>Process.Start(new ProcessStartInfo("ms-settings:display"){UseShellExecute=true});
        widgetsButton.Click+=(s,e)=>OpenWidgets();
        Shown+=(s,e)=>StartWidgets();
        tray.Icon=Icon;tray.Text="Portall Display - deconnecte";tray.Visible=true;
        var menu=new ContextMenuStrip();
        menu.Items.Add("Ouvrir Portall Display",null,(s,e)=>RestoreWindow());
        menu.Items.Add("Widgets",null,(s,e)=>OpenWidgets());
        menu.Items.Add(trayConnect);menu.Items.Add(trayDisconnect);
        menu.Items.Add(new ToolStripSeparator());
        menu.Items.Add("Quitter",null,(s,e)=>Close());
        tray.ContextMenuStrip=menu;trayDisconnect.Enabled=false;
        trayConnect.Click+=(s,e)=>{RestoreWindow();StartConnection();};
        trayDisconnect.Click+=(s,e)=>Disconnect();
        tray.DoubleClick+=(s,e)=>RestoreWindow();
        Resize+=(s,e)=>{if(WindowState==FormWindowState.Minimized){Hide();ShowInTaskbar=false;}};
        FormClosing+=(s,e)=>{Disconnect();tray.Visible=false;tray.Dispose();menu.Dispose();};
        log.AppendText("Portall - bureau etendu uniquement. Aucun ecran physique ne sera capture.\r\n");
    }
    void RestoreWindow(){ShowInTaskbar=true;Show();WindowState=FormWindowState.Normal;Activate();}
    // Portall Widgets lives in its own file and needs Microsoft's WebView2
    // libraries beside this program. Each call into it is a method of its own,
    // so a missing library costs the widgets and never the picture.
    void StartWidgets(){
        try{StartWidgetsNow();}
        catch(Exception e){widgetsButton.Enabled=false;log.AppendText("Widgets indisponibles : "+e.Message+"\r\n");}
    }
    [MethodImpl(MethodImplOptions.NoInlining)] void StartWidgetsNow(){
        widgets=new WidgetBoard(Icon);
        widgets.Log=line=>log.AppendText(line+"\r\n");
        widgets.ViewChanged=SayView;
        WidgetBoard.Instance=widgets;
        // The add-on the widgets ask for the screens' downloaded pictures is
        // the one this window connects to.
        WidgetAddon.Host=host.Text.Trim();
        host.TextChanged+=(s,e)=>WidgetAddon.Host=host.Text.Trim();
    }
    void OpenWidgets(){
        try{OpenWidgetsNow();}
        catch(Exception e){log.AppendText("Widgets indisponibles : "+e.Message+"\r\n");}
    }
    [MethodImpl(MethodImplOptions.NoInlining)] void OpenWidgetsNow(){
        if(widgets==null)StartWidgetsNow();
        if(widgetEditor!=null&&!widgetEditor.IsDisposed){
            if(widgetEditor.WindowState==FormWindowState.Minimized)widgetEditor.WindowState=FormWindowState.Normal;
            widgetEditor.Activate();return;
        }
        widgetEditor=new WidgetEditorForm(Icon,widgets);
        widgets.Editor=widgetEditor;
        widgetEditor.Show();
    }
    void WidgetsWatched(bool on){
        try{WidgetsWatchedNow(on);}catch(Exception){}
    }
    [MethodImpl(MethodImplOptions.NoInlining)] void WidgetsWatchedNow(bool on){if(widgets!=null)widgets.SetWatched(on);}
    void WidgetsInput(string line){
        if(!PortallDisplay.InputAllowed(line))return;
        try{
            Action<string> native=null;
            if(desktopTouch.Checked){
                if(!touchEventReported&&!line.StartsWith("view ",StringComparison.Ordinal)){
                    log.AppendText("Tactile : evenement recu "+line.Split(' ')[0]+"\r\n");
                    touchEventReported=true;
                }
                if(videoActive&&workerConnected&&touchInput!=null){
                    native=touchMode.SelectedIndex==1?(Action<string>)touchInput.Handle:touchInput.HandleMouse;
                }else if(!touchBlockedReported){
                    log.AppendText("Tactile : en attente du flux actif et du moniteur valide (video="+videoActive+", cible="+(touchInput!=null)+").\r\n");
                    touchBlockedReported=true;
                }
            }
            if(line.StartsWith("view ",StringComparison.Ordinal)&&touchInput!=null)touchInput.Cancel();
            WidgetsInputNow(line,native);
        }catch(Exception e){log.AppendText("Tactile: "+e.Message+"\r\n");}
    }
    [MethodImpl(MethodImplOptions.NoInlining)] void WidgetsInputNow(string line,Action<string> native){
        if(widgets!=null)widgets.Input(line,native);
        else if(native!=null)native(line);
    }
    void TouchTarget(string text){
        if(touchInput!=null){touchInput.Dispose();touchInput=null;}
        var a=text.Split(' ');int x,y,w,h;
        if(a.Length==4&&int.TryParse(a[0],out x)&&int.TryParse(a[1],out y)&&int.TryParse(a[2],out w)&&int.TryParse(a[3],out h)&&w>0&&h>0){
            var bounds=new Rectangle(x,y,w,h);
            if(bounds==PortallDisplay.PortallBounds()){
                touchInput=new DesktopTouch(bounds,line=>log.AppendText(line+"\r\n"));
                log.AppendText("Tactile : moniteur Portall valide "+bounds+"\r\n");
            }else log.AppendText("Tactile : geometrie Portall refusee "+bounds+"\r\n");
        }
    }
    void RunSpeedTest(){
        if(worker!=null||testingSpeed)return;
        string h=host.Text.Trim();
        if(Uri.CheckHostName(h)==UriHostNameType.Unknown){MessageBox.Show("Adresse IP ou nom de serveur invalide.");return;}
        testingSpeed=true;connect.Enabled=false;trayConnect.Enabled=false;speedTest.Enabled=false;host.Enabled=false;
        log.AppendText("Test TLS PC -> Home Assistant (8 MiB) : video deconnectee.\r\n");
        new Thread(()=>{
            string result;
            try{result=PortallDisplay.SpeedTest(h);}catch(Exception e){result="Speedtest: "+e.Message;}
            if(!IsDisposed&&IsHandleCreated)try{BeginInvoke((Action)(()=>{
                testingSpeed=false;connect.Enabled=true;trayConnect.Enabled=true;speedTest.Enabled=true;host.Enabled=true;
                log.AppendText(result+"\r\n");
            }));}catch(InvalidOperationException){}
        }){IsBackground=true}.Start();
    }
    void StartConnection() {
        if(worker!=null||testingSpeed)return;
        string h=host.Text.Trim();
        if(Uri.CheckHostName(h)==UriHostNameType.Unknown){MessageBox.Show("Adresse IP ou nom de serveur invalide.");return;}
        try {
            var p=new Process {StartInfo=new ProcessStartInfo(Application.ExecutablePath,"--worker "+h+(forget.Checked?" --forget":"")) {
                UseShellExecute=false,CreateNoWindow=true,RedirectStandardInput=true,RedirectStandardOutput=true,RedirectStandardError=true
            },EnableRaisingEvents=true};
            p.StartInfo.EnvironmentVariables["PORTALL_AV_OFFSET_MS"]=avOffset.Value.ToString();
            p.StartInfo.EnvironmentVariables["PORTALL_VIDEO_PIPELINE"]=videoPipeline.Checked?"1":"0";
            p.StartInfo.EnvironmentVariables["PORTALL_ASYNC_ACK"]=asyncAck.Checked?"1":"0";
            p.StartInfo.EnvironmentVariables["PORTALL_LATEST_JPEG"]=latestJpeg.Checked?"1":"0";
            p.StartInfo.EnvironmentVariables["PORTALL_CURSOR_STREAM"]=independentCursor.Checked?"1":"0";
            p.StartInfo.EnvironmentVariables["PORTALL_CAPTURE_MODE"]=captureMode.SelectedIndex==1?"cpu":captureMode.SelectedIndex==2?"gpu":"auto";
            p.StartInfo.EnvironmentVariables["PORTALL_VIDEO_WINDOW"]=videoWindow.Value.ToString(System.Globalization.CultureInfo.InvariantCulture);
            p.StartInfo.EnvironmentVariables["PORTALL_TCP_BUFFER_KIB"]=tcpBuffer.Value.ToString(System.Globalization.CultureInfo.InvariantCulture);
            p.StartInfo.EnvironmentVariables["PORTALL_ADAPTIVE_JPEG"]=adaptiveJpeg.Checked?"1":"0";
            captureMode.Enabled=independentCursor.Enabled=latestJpeg.Enabled=videoWindow.Enabled=tcpBuffer.Enabled=adaptiveJpeg.Enabled=speedTest.Enabled=false;
            asyncAck.Enabled=false;videoPipeline.Enabled=false;avOffset.Enabled=false;workerConnected=false;worker=p;connect.Enabled=false;stop.Enabled=true;host.Enabled=false;forget.Enabled=false;trayConnect.Enabled=false;trayDisconnect.Enabled=true;tray.Text="Portall Display - connexion";
            p.OutputDataReceived+=(s,e)=>Receive(p,e.Data);
            p.ErrorDataReceived+=(s,e)=>Receive(p,e.Data);
            p.Exited+=(s,e)=>{try{p.WaitForExit();}catch(InvalidOperationException){}if(!IsDisposed&&IsHandleCreated)BeginInvoke((Action)(()=>{if(worker==p){log.AppendText("Connexion terminee.\r\n");Reset();}}));};
            p.Start();p.BeginOutputReadLine();p.BeginErrorReadLine();
        }catch(Exception e){MessageBox.Show(e.Message);Disconnect();}
    }
    const string InputPrefix="PORTALL-INPUT ", ViewPrefix="VIEW ", TouchTargetPrefix="PORTALL-TOUCH-TARGET ";
    // The board's view, for the worker to pass on to the add-on.
    // Only once the worker is connected: before that its standard input is
    // where the pairing's yes or no is read, and a VIEW line there would be
    // taken for the answer.
    bool workerConnected;
    void SayView(string view){
        var p=worker;
        if(p==null||view==null||!workerConnected)return;
        try{if(!p.HasExited){p.StandardInput.WriteLine(ViewPrefix+view);p.StandardInput.Flush();}}catch(Exception){}
    }
    string CurrentView(){try{return CurrentViewNow();}catch(Exception){return null;}}
    [MethodImpl(MethodImplOptions.NoInlining)] string CurrentViewNow(){return widgets!=null?widgets.View:null;}
    void Receive(Process p,string line) {
        if(line==null||IsDisposed||!IsHandleCreated)return;
        int received=Environment.TickCount;
        BeginInvoke((Action)(()=>{
            if(worker!=p)return;
            if(line.StartsWith(TouchTargetPrefix,StringComparison.Ordinal)){TouchTarget(line.Substring(TouchTargetPrefix.Length));return;}
            if(line.StartsWith(InputPrefix,StringComparison.Ordinal)){if(unchecked(Environment.TickCount-received)<250)WidgetsInput(line.Substring(InputPrefix.Length));else if(desktopTouch.Checked&&!touchBlockedReported){log.AppendText("Tactile : evenement trop ancien ignore.\r\n");touchBlockedReported=true;}return;}
            log.AppendText(line+"\r\n");
            if(line.StartsWith("Connected.",StringComparison.Ordinal)){workerConnected=true;SayView(CurrentView());}
            if(line.StartsWith("En veille",StringComparison.Ordinal)){tray.Text="Portall Display - en veille";videoActive=false;if(touchInput!=null)touchInput.Cancel();StopAudioTest();WidgetsWatched(false);}
            if(line.StartsWith("Ecran secondaire actif",StringComparison.Ordinal)){tray.Text="Portall Display - actif";videoActive=true;RefreshAudio();WidgetsWatched(true);}
            if(line.StartsWith("Code: ",StringComparison.Ordinal)) {
                RestoreWindow();
                bool ok=MessageBox.Show("Code : "+line.Substring(6)+"\r\n\r\nComparez avec votre ecran Portall. Les deux codes sont-ils identiques ?","Appairage Portall",MessageBoxButtons.YesNo,MessageBoxIcon.Question,MessageBoxDefaultButton.Button2)==DialogResult.Yes;
                try{if(!p.HasExited){p.StandardInput.WriteLine(ok?"o":"n");p.StandardInput.Flush();}}catch(IOException){}
            }
        }));
    }
    sealed class AppChoice {
        public readonly int Pid;
        public readonly bool Playing;
        readonly string title;
        public AppChoice(Process p,string detail,string state,bool playing){
            Pid=p.Id;Playing=playing;
            title=(state==null?"":state+" : ")+p.ProcessName+" ("+Pid+")"+(string.IsNullOrEmpty(detail)?"":" - "+detail);
        }
        public override string ToString(){return title;}
    }
    // The programs Windows says have a sound open come first, the ones playing
    // now at the top: the process that plays is often not the one with the
    // window (Wallpaper Engine plays from wallpaper64.exe, its window is
    // wallpaperui.exe's), and capturing the window's process records silence.
    // Every other program with a window follows, as before.
    List<AppChoice> AppChoices(){
        int selfId; using(var self=Process.GetCurrentProcess()) selfId=self.Id;
        string failure;
        var sessions=AudioSessions(out failure);
        if(failure!=null)log.AppendText("Audio: "+failure+"\r\n");
        var sounding=new List<AppChoice>();
        var windows=new List<AppChoice>();
        foreach(var pair in sessions){
            if(pair.Key==selfId)continue;
            try{
                using(var p=Process.GetProcessById(pair.Key))
                    sounding.Add(new AppChoice(p,Describe(p),pair.Value?"Joue du son":"Son ouvert",pair.Value));
            }catch(ArgumentException){}catch(InvalidOperationException){}
        }
        foreach(var process in Process.GetProcesses()){
            using(process){
                try {
                    if(process.MainWindowHandle!=IntPtr.Zero && process.Id!=selfId && !sessions.ContainsKey(process.Id))
                        windows.Add(new AppChoice(process,process.MainWindowTitle,null,false));
                } catch(InvalidOperationException){} catch(System.ComponentModel.Win32Exception){}
            }
        }
        sounding.Sort((a,b)=>a.Playing!=b.Playing?(a.Playing?-1:1):string.Compare(a.ToString(),b.ToString(),StringComparison.CurrentCultureIgnoreCase));
        windows.Sort((a,b)=>string.Compare(a.ToString(),b.ToString(),StringComparison.CurrentCultureIgnoreCase));
        sounding.AddRange(windows);
        return sounding;
    }
    // A sound process rarely has a window title: its file description
    // ("Wallpaper Engine", "Microsoft Edge") says what it is. A process this
    // one may not open (one running as administrator) keeps its name alone.
    static string Describe(Process p){
        try{if(!string.IsNullOrEmpty(p.MainWindowTitle))return p.MainWindowTitle;}catch(InvalidOperationException){}
        try{return p.MainModule.FileVersionInfo.FileDescription;}
        catch(System.ComponentModel.Win32Exception){}catch(InvalidOperationException){}catch(NotSupportedException){}
        return null;
    }
    static Dictionary<int,bool> AudioSessions(out string failure){
        failure=null;
        var found=new Dictionary<int,bool>();
        string helper=Path.Combine(AppDomain.CurrentDomain.BaseDirectory,"PortallMonitor.exe");
        if(!File.Exists(helper)){failure="PortallMonitor.exe absent : seules les applications avec une fenetre sont proposees.";return found;}
        try{
            using(var p=Process.Start(new ProcessStartInfo(helper,"--audio-apps"){
                UseShellExecute=false,CreateNoWindow=true,RedirectStandardOutput=true,RedirectStandardError=true})){
                var output=p.StandardOutput.ReadToEndAsync();
                var error=p.StandardError.ReadToEndAsync();
                if(!p.WaitForExit(4000)){
                    try{p.Kill();}catch(InvalidOperationException){}catch(System.ComponentModel.Win32Exception){}
                    failure="Windows ne repond pas sur les sons ouverts : seules les applications avec une fenetre sont proposees.";
                    return found;
                }
                p.WaitForExit();
                ParseSessions(output.Result,found);
                if(p.ExitCode!=0)failure="liste des sons Windows indisponible ("+error.Result.Trim()+").";
            }
        }catch(Exception e){failure="liste des sons Windows indisponible ("+e.Message+").";}
        return found;
    }
    // "<pid>\tplaying" or "<pid>\topen" per line, from PortallMonitor.exe
    // --audio-apps. A process with sessions on several outputs is playing if
    // any of them is.
    internal static void ParseSessions(string output,Dictionary<int,bool> found){
        foreach(var raw in output.Split('\n')){
            var parts=raw.Trim().Split('\t');
            int id;bool before;
            if(parts.Length!=2||!int.TryParse(parts[0],out id)||id<=0)continue;
            if(parts[1]!="playing"&&parts[1]!="open")continue;
            found[id]=parts[1]=="playing"||(found.TryGetValue(id,out before)&&before);
        }
    }
    static bool SessionsSelfTest(){
        var found=new Dictionary<int,bool>();
        ParseSessions("1234\topen\r\n5678\topen\n1234\tplaying\n42\tplaying\n42\topen\n0\tplaying\nabc\tplaying\n77\tloud\n\n",found);
        bool a,b,c;
        return found.Count==3&&found.TryGetValue(1234,out a)&&a&&found.TryGetValue(5678,out b)&&!b&&found.TryGetValue(42,out c)&&c;
    }
    void RefreshAudio(){
        audioButton.Enabled=videoActive && audioTest==null;
        appAudio.Enabled=videoActive;
        endpoint.Enabled=videoActive && audioTest==null;
        appAudio.Text=audioTest==null ? "Son d’une application" : "Arreter le son";
    }
    void StartAudio(int pid){
        if(!videoActive||worker==null||audioTest!=null)return;
        var p=new Process {StartInfo=new ProcessStartInfo(Application.ExecutablePath,(pid==0 ? "--audio-test " : "--app-audio "+pid+" ")+host.Text.Trim()){
            UseShellExecute=false,CreateNoWindow=true,RedirectStandardOutput=true,RedirectStandardError=true,
            StandardOutputEncoding=System.Text.Encoding.UTF8,StandardErrorEncoding=System.Text.Encoding.UTF8
        },EnableRaisingEvents=true};
        p.StartInfo.EnvironmentVariables["PORTALL_AV_OFFSET_MS"]=avOffset.Value.ToString();
        audioTest=p;RefreshAudio();
        p.OutputDataReceived+=(s,e)=>AudioLog(p,e.Data);
        p.ErrorDataReceived+=(s,e)=>AudioLog(p,e.Data);
        p.Exited+=(s,e)=>{
            try{p.WaitForExit();}catch(InvalidOperationException){}
            if(!IsDisposed&&IsHandleCreated)BeginInvoke((Action)(()=>{
                if(audioTest==p){audioTest=null;p.Dispose();RefreshAudio();}
            }));
        };
        try{p.Start();p.BeginOutputReadLine();p.BeginErrorReadLine();}
        catch(Exception e){log.AppendText("Audio: "+e.Message+"\r\n");StopAudioTest();}
    }
    void AudioLog(Process p,string line){
        if(line==null||IsDisposed||!IsHandleCreated)return;
        BeginInvoke((Action)(()=>{if(audioTest==p)log.AppendText(line+"\r\n");}));
    }
    void StopAudioTest(){
        var p=audioTest;audioTest=null;
        if(p!=null){try{if(!p.HasExited)p.Kill();}catch(InvalidOperationException){}finally{p.Dispose();}}
        RefreshAudio();
    }
    void Reset(){captureMode.Enabled=independentCursor.Enabled=latestJpeg.Enabled=videoWindow.Enabled=tcpBuffer.Enabled=adaptiveJpeg.Enabled=speedTest.Enabled=true;asyncAck.Enabled=true;videoPipeline.Enabled=true;avOffset.Enabled=true;videoActive=false;if(touchInput!=null){touchInput.Dispose();touchInput=null;}StopAudioTest();var p=worker;worker=null;if(p!=null)p.Dispose();connect.Enabled=true;stop.Enabled=false;host.Enabled=true;forget.Enabled=true;trayConnect.Enabled=true;trayDisconnect.Enabled=false;tray.Text="Portall Display - deconnecte";}
    void Disconnect(){var p=worker;if(p!=null){try{if(!p.HasExited)p.Kill();}catch(InvalidOperationException){}Reset();}}
    [STAThread] static int Main(string[] args){
        if(args.Length==1&&args[0]=="--self-test"){PortallDisplay.SelfTest();return SessionsSelfTest()&&DesktopTouch.SelfTest()&&WidgetSelfTest.Run()?0:1;}
        int pid=0;
        if((args.Length==2&&args[0]=="--audio-test") ||
           (args.Length==3&&args[0]=="--app-audio"&&int.TryParse(args[1],out pid)&&(pid>0||pid==-1))){
            Console.SetOut(new StreamWriter(Console.OpenStandardOutput(),new System.Text.UTF8Encoding(false)){AutoFlush=true});
            Console.SetError(new StreamWriter(Console.OpenStandardError(),new System.Text.UTF8Encoding(false)){AutoFlush=true});
            Process device = null;
            try {
                if(pid < 0) {
                    var path = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles),"Portall Display","PortallMonitor.exe");
                    using(var self=Process.GetCurrentProcess())
                        device=Process.Start(new ProcessStartInfo(path,"--audio-parent "+self.Id) {
                            UseShellExecute=true,Verb="runas",WindowStyle=ProcessWindowStyle.Hidden
                        });
                    if(device==null) throw new IOException("Creation du peripherique Portall Audio impossible.");
                }
                int failures=0;
                while(true){
                    var session=Stopwatch.StartNew();
                    try{PortallDisplay.SendAudio(args[args.Length-1],pid);return 0;}
                    catch(PortallDisplay.AudioInterrupted e){
                        if(pid==0)throw;
                        if(session.ElapsedMilliseconds>=30000)failures=0;
                        if(++failures>4)throw;
                        Console.Error.WriteLine("Audio: "+e.Message+"; reconnexion "+failures+"/4");
                        Thread.Sleep(500*(1<<(failures-1)));
                    }
                }
            }
            catch(Exception e){Console.Error.WriteLine("Audio: "+e.Message);return 1;}
            finally{if(device!=null)device.Dispose();}
        }
        if(args.Length>=2&&args[0]=="--worker") {
            Console.SetOut(new StreamWriter(Console.OpenStandardOutput()){AutoFlush=true});
            Console.SetError(new StreamWriter(Console.OpenStandardError()){AutoFlush=true});
            Console.SetIn(new StreamReader(Console.OpenStandardInput()));
            Process helper=null;
            try {
                PortallDisplay.DpiAware();
                // SwDeviceCreate requires administrator access. Elevate only the
                // installed helper, never the network/capture worker.
                string installed=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles),"Portall Display","PortallMonitor.exe");
                if(!File.Exists(installed))throw new Exception("Assistant Portall absent : reinstallez PortallSetup.");
                Console.WriteLine("Autorisez la demande Windows (UAC) pour creer le moniteur virtuel.");
                helper=Process.Start(new ProcessStartInfo(installed,
                    "--parent "+Process.GetCurrentProcess().Id){UseShellExecute=true,Verb="runas",WindowStyle=ProcessWindowStyle.Hidden});
                if(helper==null)throw new Exception("Assistant Portall non demarre.");
                int screen=PortallDisplay.WaitForPortall(helper);
                // Touches from the panel go up to the window, which hands
                // them to the widget board; this process only carries them.
                PortallDisplay.InputSink=line=>Console.WriteLine(InputPrefix+line);
                // Once connected, the window tells this process what the
                // Portall screen shows ("VIEW widgets|desktop|none") on its
                // standard input, for the panel's Bureau / Widgets button.
                PortallDisplay.OnConnected=()=>{
                    var bounds=PortallDisplay.PortallBounds();
                    Console.WriteLine(TouchTargetPrefix+bounds.X+" "+bounds.Y+" "+bounds.Width+" "+bounds.Height);
                    new Thread(()=>{
                        try{
                            string said;
                            while((said=Console.In.ReadLine())!=null)
                                if(said.StartsWith(ViewPrefix,StringComparison.Ordinal))PortallDisplay.BoardView=said.Substring(ViewPrefix.Length);
                        }catch(IOException){}
                    }){IsBackground=true}.Start();
                };
                PortallDisplay.Run(args[1],screen,0,0,0,args.Length==3&&args[2]=="--forget",true);
                return 0;
            }catch(System.ComponentModel.Win32Exception e){
                Console.Error.WriteLine(e.NativeErrorCode==1223?"Autorisation Windows annulee. Le moniteur ne peut pas etre cree.":e.Message);return 1;
            }catch(Exception e){Console.Error.WriteLine(e.Message);return 1;}
            // The elevated helper owns a SYNCHRONIZE handle to this worker.
            // Worker termination releases the monitor; no cross-privilege Kill.
            finally{if(helper!=null)helper.Dispose();}
        }
        PortallDisplay.DpiAware();Application.EnableVisualStyles();Application.Run(new PortallApp());return 0;
    }
}
