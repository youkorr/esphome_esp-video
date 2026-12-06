// Portall Studio preview - standalone dashboard companion, no driver or transport changes.
using System;
using System.Collections;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Net;
using System.Net.Http;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Forms;

namespace PortallStudio {
    static class Program {
        [STAThread] static int Main(string[] args) {
            if (args.Length == 1 && args[0] == "--self-test") {
                if (!DisplayTarget.IsPortallId(@"MONITOR\PTL0001\TEST") ||
                    !DisplayTarget.IsPortallId(@"\\?\DISPLAY#PTL0001#TEST") ||
                    DisplayTarget.IsPortallId(@"MONITOR\DEL1234\TEST") ||
                    DisplayTarget.IsPortallId(null)) return 1;
                if (Api.Root("https://server.example:8006").Port != 8006) return 2;
                try { Api.Root("http://server.example"); return 3; } catch (ArgumentException) {}
                var d = Json.Parse("{\"t\":\"status\",\"cpu\":12,\"ram\":[1024,2048]}");
                if (Json.Number(d,"cpu") != 12 || Json.Array(d,"ram").Length != 2) return 4;
                return 0;
            }
            try { Native.SetProcessDpiAwarenessContext(new IntPtr(-4)); } catch (EntryPointNotFoundException) {}
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            using (var app = new Studio()) Application.Run(app);
            return 0;
        }
    }
    static class Palette {
        public static readonly Color Bg=Color.FromArgb(14,19,30), Side=Color.FromArgb(20,27,42),
            Card=Color.FromArgb(29,38,55), Ink=Color.FromArgb(235,240,250),
            Sub=Color.FromArgb(155,171,193), Accent=Color.FromArgb(120,145,255),
            Good=Color.FromArgb(97,222,182), Warn=Color.FromArgb(255,191,116);
        public static Font Font(float size, bool bold=false) { return new Font("Segoe UI",size,bold?FontStyle.Bold:FontStyle.Regular); }
        public static Label Label(string t,float size=11,bool bold=false) {
            return new Label {Text=t,ForeColor=bold?Ink:Sub,Font=Font(size,bold),AutoSize=true,Margin=new Padding(8,5,8,5)};
        }
        public static Button Button(string t,EventHandler click) {
            var b=new Button {Text=t,AutoSize=true,MinimumSize=new Size(105,35),BackColor=Card,ForeColor=Ink,
                FlatStyle=FlatStyle.Flat,Font=Font(10),Margin=new Padding(5),Cursor=Cursors.Hand};
            b.FlatAppearance.BorderColor=Color.FromArgb(61,74,98); b.Click+=click;return b;
        }
        public static TextBox Entry(string t="",bool secret=false) {
            return new TextBox {Text=t,Width=420,BackColor=Card,ForeColor=Ink,BorderStyle=BorderStyle.FixedSingle,
                Font=Font(11),UseSystemPasswordChar=secret,Margin=new Padding(8,3,8,8)};
        }
    }
    static class Json {
        public static Dictionary<string,object> Parse(string s) {
            return new JavaScriptSerializer {MaxJsonLength=4*1024*1024}.DeserializeObject(s) as Dictionary<string,object>;
        }
        public static object Get(Dictionary<string,object> d,string key) { object v;return d!=null&&d.TryGetValue(key,out v)?v:null; }
        public static Dictionary<string,object> Map(Dictionary<string,object> d,string key) {return Get(d,key) as Dictionary<string,object>;}
        public static object[] Array(Dictionary<string,object> d,string key) {return Get(d,key) as object[]??new object[0];}
        public static double Number(Dictionary<string,object> d,string key) {return Num(Get(d,key));}
        public static double Num(object v) {double n;return v!=null&&double.TryParse(Convert.ToString(v,CultureInfo.InvariantCulture),NumberStyles.Float,CultureInfo.InvariantCulture,out n)?n:double.NaN;}
        public static string Str(Dictionary<string,object> d,string key) {return Convert.ToString(Get(d,key),CultureInfo.InvariantCulture)??"";}
    }
    static class Native {
        [DllImport("user32.dll")] public static extern bool SetProcessDpiAwarenessContext(IntPtr c);
        [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
        [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h,out uint pid);
        [StructLayout(LayoutKind.Sequential)] public struct FT {public uint lo,hi;public ulong Value {get{return ((ulong)hi<<32)|lo;}}}
        [DllImport("kernel32.dll")] public static extern bool GetSystemTimes(out FT idle,out FT kernel,out FT user);
        [StructLayout(LayoutKind.Sequential)] public struct Memory {
            public uint length,load;public ulong total,available,pageTotal,pageAvailable,virtualTotal,virtualAvailable,extended;
        }
        [DllImport("kernel32.dll")] public static extern bool GlobalMemoryStatusEx(ref Memory m);
    }
    static class DisplayTarget {
        [StructLayout(LayoutKind.Sequential,CharSet=CharSet.Unicode)] struct Device {
            public int cb;
            [MarshalAs(UnmanagedType.ByValTStr,SizeConst=32)] public string Name;
            [MarshalAs(UnmanagedType.ByValTStr,SizeConst=128)] public string Description;
            public int Flags;
            [MarshalAs(UnmanagedType.ByValTStr,SizeConst=128)] public string Id;
            [MarshalAs(UnmanagedType.ByValTStr,SizeConst=128)] public string Key;
        }
        [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern bool EnumDisplayDevices(string name,uint i,ref Device d,uint flags);
        [StructLayout(LayoutKind.Sequential)] struct Rect {public int L,T,R,B;public Rectangle Bounds{get{return Rectangle.FromLTRB(L,T,R,B);}}}
        [StructLayout(LayoutKind.Sequential,CharSet=CharSet.Unicode)] struct Info {
            public int Size;public Rect Monitor,Work;public uint Flags;
            [MarshalAs(UnmanagedType.ByValTStr,SizeConst=32)] public string Name;
        }
        delegate bool Callback(IntPtr monitor,IntPtr dc,IntPtr rect,IntPtr data);
        [DllImport("user32.dll")] static extern bool EnumDisplayMonitors(IntPtr dc,IntPtr clip,Callback cb,IntPtr data);
        [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern bool GetMonitorInfo(IntPtr monitor,ref Info info);
        public sealed class Target {public Rectangle Bounds;public string Name;public bool Primary,Portall;}
        public static bool IsPortallId(string id) {return !String.IsNullOrEmpty(id)&&(id.StartsWith(@"MONITOR\PTL0001\",StringComparison.OrdinalIgnoreCase)||id.StartsWith(@"\\?\DISPLAY#PTL0001#",StringComparison.OrdinalIgnoreCase));}
        static bool OnlyPortall(string name) {
            int yes=0,no=0;
            for(uint i=0;;i++) {
                var d=new Device();d.cb=Marshal.SizeOf(typeof(Device));
                if(!EnumDisplayDevices(name,i,ref d,0))break;
                if((d.Flags&1)==0)continue;
                if(IsPortallId(d.Id))yes++;else no++;
            }
            return yes==1&&no==0;
        }
        public static Target Find() {
            var all=new List<Target>();bool ok=true;
            Callback cb=delegate(IntPtr h,IntPtr dc,IntPtr rect,IntPtr data) {
                var i=new Info();i.Size=Marshal.SizeOf(typeof(Info));
                if(!GetMonitorInfo(h,ref i)){ok=false;return false;}
                all.Add(new Target {Bounds=i.Monitor.Bounds,Name=i.Name,Primary=(i.Flags&1)!=0,Portall=OnlyPortall(i.Name)});
                return true;
            };
            bool enumerated=EnumDisplayMonitors(IntPtr.Zero,IntPtr.Zero,cb,IntPtr.Zero);GC.KeepAlive(cb);
            if(!ok||!enumerated)return null;
            var found=all.Where(m=>m.Portall&&!m.Primary&&m.Bounds.Width>0&&m.Bounds.Height>0).ToArray();
            if(found.Length!=1||all.Any(m=>m!=found[0]&&m.Bounds.IntersectsWith(found[0].Bounds)))return null;
            return found[0];
        }
    }
    sealed class PcReader:IDisposable {
        readonly object sync=new object();Process helper;Dictionary<string,object> last;DateTime lastAt;
        ulong prevIdle,prevTotal;bool sampled;double fallbackCpu=double.NaN;
        public static string Installed(string name) {return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles),"Portall Display",name);}
        public string Start() {
            string path=Installed("PortallMonitor.exe");
            if(!File.Exists(path))return "Assistant Portall absent : CPU/RAM locaux disponibles.";
            try {
                helper=new Process {StartInfo=new ProcessStartInfo(path,"--pc-status "+Process.GetCurrentProcess().Id) {
                    UseShellExecute=false,CreateNoWindow=true,RedirectStandardInput=true,RedirectStandardOutput=true,
                    StandardOutputEncoding=new UTF8Encoding(false)}};
                helper.OutputDataReceived+=delegate(object sender,DataReceivedEventArgs e) {
                    if(e.Data==null||!e.Data.StartsWith("{\"t\":\"status\"",StringComparison.Ordinal))return;
                    try {var d=Json.Parse(e.Data);if(d!=null)lock(sync){last=d;lastAt=DateTime.UtcNow;}}catch(ArgumentException){}
                };
                helper.Start();helper.BeginOutputReadLine();return "Assistant PC Portall démarré.";
            } catch(Exception e) {return "Assistant PC indisponible : "+e.GetType().Name;}
        }
        public Dictionary<string,object> Snapshot() {
            lock(sync) if(last!=null&&(DateTime.UtcNow-lastAt).TotalSeconds<5)return last;
            Native.FT i,k,u;
            if(Native.GetSystemTimes(out i,out k,out u)) {
                ulong t=k.Value+u.Value;
                if(sampled&&t>prevTotal&&i.Value>=prevIdle)fallbackCpu=Math.Max(0,Math.Min(100,100.0*(1.0-(double)(i.Value-prevIdle)/(t-prevTotal))));
                prevIdle=i.Value;prevTotal=t;sampled=true;
            }
            var m=new Native.Memory();m.length=(uint)Marshal.SizeOf(typeof(Native.Memory));
            var d=new Dictionary<string,object>();d["cpu"]=double.IsNaN(fallbackCpu)?null:(object)fallbackCpu;
            if(Native.GlobalMemoryStatusEx(ref m))d["ram"]=new object[]{m.total-m.available,m.total};
            return d;
        }
        public bool Send(string command) {
            try {if(helper==null||helper.HasExited)return false;helper.StandardInput.WriteLine(command);helper.StandardInput.Flush();return true;}catch(Exception){return false;}
        }
        public void Dispose() {
            if(helper==null)return;
            try {helper.StandardInput.Close();if(!helper.WaitForExit(1500))helper.Kill();}catch(Exception){}
            helper.Dispose();helper=null;
        }
    }
    static class Api {
        public static Uri Root(string text) {
            Uri u;
            if(!Uri.TryCreate(text.Trim(),UriKind.Absolute,out u)||u.Scheme!="https"||!String.IsNullOrEmpty(u.UserInfo)||
                u.AbsolutePath!="/"||!String.IsNullOrEmpty(u.Query)||!String.IsNullOrEmpty(u.Fragment))
                throw new ArgumentException("Adresse HTTPS attendue, sans chemin ni identifiants.");
            return u;
        }
        public static async Task<Dictionary<string,object>> Read(string kind,string address,string token) {
            var root=Root(address);
            if(String.IsNullOrWhiteSpace(token)||token.Contains("\r")||token.Contains("\n"))throw new ArgumentException("Jeton de lecture requis.");
            using(var handler=new HttpClientHandler {AllowAutoRedirect=false})
            using(var client=new HttpClient(handler) {Timeout=TimeSpan.FromSeconds(8),MaxResponseContentBufferSize=4*1024*1024}) {
                string path=kind=="Unraid"?"/graphql":kind=="Proxmox"?"/api2/json/cluster/resources":"/api/states";
                using(var request=new HttpRequestMessage(kind=="Unraid"?HttpMethod.Post:HttpMethod.Get,new Uri(root,path))) {
                    if(kind=="Unraid") {
                        request.Headers.Add("x-api-key",token);
                        request.Content=new StringContent("{\"query\":\"query { metrics { cpu { percentTotal } memory { percentTotal } } array { state } }\"}",Encoding.UTF8,"application/json");
                    } else request.Headers.TryAddWithoutValidation("Authorization",(kind=="Proxmox"?"PVEAPIToken=":"Bearer ")+token);
                    using(var response=await client.SendAsync(request).ConfigureAwait(false)) {
                        if(!response.IsSuccessStatusCode)throw new InvalidOperationException("HTTP "+(int)response.StatusCode);
                        string body=await response.Content.ReadAsStringAsync().ConfigureAwait(false);
                        if(kind=="Home Assistant")body="{\"data\":"+body+"}";
                        var d=Json.Parse(body);if(d==null)throw new InvalidOperationException("Réponse JSON invalide.");
                        if(Json.Get(d,"errors")!=null)throw new InvalidOperationException("Requête GraphQL refusée (vérifier version et droits).");
                        if(Json.Get(d,"data")==null)throw new InvalidOperationException("Réponse sans données.");
                        return d;
                    }
                }
            }
        }
        public static string Summary(string kind,Dictionary<string,object> d) {
            if(kind=="Unraid") {
                var data=Json.Map(d,"data");var metrics=Json.Map(data,"metrics");
                return "CPU "+Studio.Percent(Json.Number(Json.Map(metrics,"cpu"),"percentTotal"))+
                    "   •   RAM "+Studio.Percent(Json.Number(Json.Map(metrics,"memory"),"percentTotal"))+
                    "\r\nArray : "+Json.Str(Json.Map(data,"array"),"state");
            }
            var items=Json.Array(d,"data").OfType<Dictionary<string,object>>().ToArray();
            if(kind=="Proxmox") {
                var nodes=items.Where(x=>Json.Str(x,"type")=="node").ToArray();
                var vm=items.Where(x=>Json.Str(x,"type")=="qemu"||Json.Str(x,"type")=="lxc").ToArray();
                return nodes.Count(x=>Json.Str(x,"status")=="online")+"/"+nodes.Length+" nœuds en ligne   •   "+
                    vm.Count(x=>Json.Str(x,"status")=="running")+"/"+vm.Length+" VM / LXC actifs\r\n"+
                    items.Count(x=>Json.Str(x,"type")=="storage")+" stockages visibles";
            }
            return items.Length+" entités accessibles   •   "+items.Count(x=>Json.Str(x,"state")=="unavailable")+" indisponibles";
        }
    }
    sealed class VisualStyle {
        public string Theme="Prism", Meter="Jauges";
        public Color? Background, Text;
        public readonly Dictionary<string,Color> Accents=new Dictionary<string,Color>();
        public Color Accent(string name) {
            Color c;if(Accents.TryGetValue(name,out c))return c;
            Color[] colors=Theme=="Ocean"?new[]{Color.FromArgb(34,211,238),Color.FromArgb(56,189,248),Color.FromArgb(45,212,191),Color.FromArgb(96,165,250)}:
                Theme=="Sunset"?new[]{Color.FromArgb(251,113,133),Color.FromArgb(251,146,60),Color.FromArgb(250,204,21),Color.FromArgb(232,121,249)}:
                new[]{Color.FromArgb(139,122,255),Color.FromArgb(32,223,191),Color.FromArgb(72,174,255),Color.FromArgb(255,176,77),Color.FromArgb(244,114,182),Color.FromArgb(110,231,143)};
            string[] names={"CPU","GPU","RAM","VRAM","Disque C:","Réseau","Horloge","Média","Application active","Unraid","Proxmox","Home Assistant"};
            int i=Array.IndexOf(names,name);return colors[Math.Max(0,i)%colors.Length];
        }
        public Color Bg {get{return Background??(Theme=="Clair"?Color.FromArgb(224,233,248):Theme=="Sunset"?Color.FromArgb(44,23,45):Theme=="Ocean"?Color.FromArgb(9,35,52):Color.FromArgb(15,18,40));}}
        public Color Ink {get{return Text??(Theme=="Clair"?Color.FromArgb(29,40,67):Color.FromArgb(245,248,255));}}
        public Color Tile {get{return Theme=="Clair"?Color.FromArgb(247,249,255):Color.FromArgb(29,36,61);}}
    }
    sealed class WidgetCanvas:Control {
        readonly bool editor; readonly VisualStyle style;
        string[] names=new string[0];Dictionary<string,string> data=new Dictionary<string,string>();
        readonly List<RectangleF> rects=new List<RectangleF>();
        readonly Dictionary<string,List<double>> history;
        public string Selected;public double Aspect=1.6;
        public event Action<string> SelectWidget;
        public event Action<string,string> ReorderWidget;
        string dragging;Point origin;RectangleF screen;
        public WidgetCanvas(bool edit,VisualStyle st,Dictionary<string,List<double>> h) {
            editor=edit;style=st;history=h;DoubleBuffered=true;ResizeRedraw=true;BackColor=Palette.Bg;TabStop=false;
            SetStyle(ControlStyles.AllPaintingInWmPaint|ControlStyles.UserPaint|ControlStyles.OptimizedDoubleBuffer,true);
        }
        public void UpdateData(string[] n,Dictionary<string,string> d) {names=n;data=d;Invalidate();}
        static System.Drawing.Drawing2D.GraphicsPath Rounded(RectangleF r,float radius) {
            var p=new System.Drawing.Drawing2D.GraphicsPath();float k=Math.Min(radius*2,Math.Min(r.Width,r.Height));
            if(k<1){p.AddRectangle(r);return p;}
            p.AddArc(r.X,r.Y,k,k,180,90);p.AddArc(r.Right-k,r.Y,k,k,270,90);p.AddArc(r.Right-k,r.Bottom-k,k,k,0,90);p.AddArc(r.X,r.Bottom-k,k,k,90,90);p.CloseFigure();return p;
        }
        static void Fill(Graphics g,RectangleF r,Color color,float radius) {using(var path=Rounded(r,radius))using(var b=new SolidBrush(color))g.FillPath(b,path);}
        static void Line(Graphics g,RectangleF r,Color color,float radius,float width) {using(var path=Rounded(r,radius))using(var p=new Pen(color,width))g.DrawPath(p,path);}
        static void Txt(Graphics g,string text,RectangleF r,Color c,float size,bool bold=false,bool center=false) {
            if(r.Width<1||r.Height<1)return;
            using(var f=new Font("Segoe UI",Math.Max(7,size),bold?FontStyle.Bold:FontStyle.Regular,GraphicsUnit.Pixel))
            using(var b=new SolidBrush(c))using(var fmt=new StringFormat {Alignment=center?StringAlignment.Center:StringAlignment.Near,LineAlignment=StringAlignment.Center,Trimming=StringTrimming.EllipsisCharacter}) {
                g.DrawString(text??"",f,b,r,fmt);
            }
        }
        static double Ratio(string value) {
            if(String.IsNullOrEmpty(value))return double.NaN;
            double n,t;var p=value.Split('/');
            if(value.EndsWith("%")&&double.TryParse(value.TrimEnd('%',' '),out n))return Math.Max(0,Math.Min(1,n/100));
            if(p.Length==2&&double.TryParse(p[0].Trim(),out n)&&double.TryParse(p[1].Replace("Gio","").Trim(),out t)&&t>0)return Math.Max(0,Math.Min(1,n/t));
            return double.NaN;
        }
        public static double Measurement(string value){return Ratio(value);}
        protected override void OnPaint(PaintEventArgs e) {
            base.OnPaint(e);var g=e.Graphics;g.SmoothingMode=System.Drawing.Drawing2D.SmoothingMode.AntiAlias;
            g.TextRenderingHint=System.Drawing.Text.TextRenderingHint.ClearTypeGridFit;
            float w=ClientSize.Width,h=ClientSize.Height;if(w<40||h<40)return;
            rects.Clear();
            if(editor) {
                float aw=w-30,ah=h-46;float sw=Math.Min(aw,(float)(ah*Aspect));float sh=(float)(sw/Aspect);
                if(sw<30||sh<30)return;
                screen=new RectangleF((w-sw)/2,(h-sh)/2+5,sw,sh);
                Fill(g,new RectangleF(screen.X-6,screen.Y-6,sw+12,sh+12),Color.FromArgb(6,9,16),11);
                Line(g,new RectangleF(screen.X-6,screen.Y-6,sw+12,sh+12),Color.FromArgb(74,87,117),11,1.3f);
                Txt(g,"APERÇU EN DIRECT",new RectangleF(10,0,w-20,21),Palette.Sub,12,true,true);
            } else screen=new RectangleF(0,0,w,h);
            var bg=style.Bg;var ink=style.Ink;
            using(var brush=new System.Drawing.Drawing2D.LinearGradientBrush(screen,bg,Color.FromArgb(Math.Min(255,bg.R+18),Math.Min(255,bg.G+12),Math.Min(255,bg.B+26)),38f))g.FillRectangle(brush,screen);
            float scale=Math.Min(screen.Width/800f,screen.Height/480f);float pad=Math.Max(4,13*scale);
            float header=Math.Max(18,40*scale);float gap=Math.Max(3,10*scale);
            Txt(g,"PORTALL  /  STUDIO",new RectangleF(screen.X+pad,screen.Y,screen.Width*.62f,header),ink,Math.Max(10,17*scale),true);
            Txt(g,DateTime.Now.ToString("HH:mm"),new RectangleF(screen.X+screen.Width*.72f,screen.Y,screen.Width*.25f,header),style.Accent("Horloge"),Math.Max(10,19*scale),true,true);
            if(names.Length==0){Txt(g,"Ajoutez un widget depuis la bibliothèque",screen,ink,18*scale,false,true);return;}
            int cols=screen.Width<screen.Height?2:names.Length<=2?names.Length:names.Length<=4?2:names.Length<=9?3:4;
            int rows=(names.Length+cols-1)/cols;
            if(screen.Width/screen.Height>2.6){cols=Math.Min(6,names.Length);rows=(names.Length+cols-1)/cols;}
            float tw=(screen.Width-2*pad-gap*(cols-1))/cols,th=(screen.Height-header-pad-gap*(rows-1))/rows;
            if(tw<8||th<8)return;
            for(int i=0;i<names.Length;i++) {
                string name=names[i],value; if(!data.TryGetValue(name,out value)||value==null)value="—";
                var r=new RectangleF(screen.X+pad+(i%cols)*(tw+gap),screen.Y+header+(i/cols)*(th+gap),tw,th);rects.Add(r);
                var a=style.Accent(name);Fill(g,r,style.Tile,Math.Max(4,10*scale));
                float line=Math.Max(2,3*scale);Fill(g,new RectangleF(r.X+gap,r.Y+gap,r.Width-2*gap,line),a,line);
                if(editor&&Selected==name)Line(g,r,a,Math.Max(4,10*scale),2);
                float left=r.X+gap,top=r.Y+gap+line+2,body=r.Height-gap*2-line-2;
                float labelH=Math.Min(body*.28f,Math.Max(12,21*scale));
                Txt(g,name.ToUpperInvariant(),new RectangleF(left,top,r.Width-gap*2,labelH),a,Math.Max(9,13*scale),true);
                double ratio=Ratio(value);
                if(!double.IsNaN(ratio)&&style.Meter=="Jauges"&&body-labelH>32&&r.Width>70) {
                    float d=Math.Min((body-labelH)*.9f,r.Width*.48f);float stroke=Math.Max(2,d*.075f);
                    var arc=new RectangleF(left+(r.Width-gap*2-d)/2,top+labelH+(body-labelH-d)/2,d,d);
                    using(var pen=new Pen(Color.FromArgb(65,a),stroke)){pen.StartCap=pen.EndCap=System.Drawing.Drawing2D.LineCap.Round;g.DrawArc(pen,arc,135,270);}
                    if(ratio>0)using(var pen=new Pen(a,stroke)){pen.StartCap=pen.EndCap=System.Drawing.Drawing2D.LineCap.Round;g.DrawArc(pen,arc,135,(float)(270*ratio));}
                    string shown=value.Contains("Gio")?Math.Round(ratio*100)+" %":value;
                    Txt(g,shown,new RectangleF(arc.X,arc.Y,arc.Width,arc.Height),ink,Math.Min(d*.25f,23*scale),true,true);
                    if(value.Contains("Gio")&&body-labelH>65*scale)Txt(g,value,new RectangleF(left,r.Bottom-gap-12*scale,r.Width-gap*2,12*scale),ink,10*scale,false,true);
                } else {
                    float barH=!double.IsNaN(ratio)&&style.Meter!="Valeurs"?Math.Max(3,6*scale):0;
                    bool graph=style.Meter=="Courbes"&&history.ContainsKey(name)&&history[name].Count>1&&body-labelH>34;
                    float graphH=graph?(body-labelH)*.33f:barH;
                    float vsize=Math.Min((body-labelH-graphH)*.55f,26*scale);
                    if(value.Length>16)vsize=Math.Min(vsize,15*scale);
                    Txt(g,value,new RectangleF(left,top+labelH,r.Width-gap*2,Math.Max(1,body-labelH-graphH)),ink,Math.Max(9,vsize),true);
                    if(graph) {
                        var samples=history[name];var pts=new PointF[samples.Count];
                        for(int j=0;j<pts.Length;j++)pts[j]=new PointF(left+(r.Width-gap*2)*j/(pts.Length-1),r.Bottom-gap-(float)samples[j]*graphH);
                        using(var pen=new Pen(a,Math.Max(1,2*scale)))g.DrawLines(pen,pts);
                    } else if(barH>0) {
                        var b=new RectangleF(left,r.Bottom-gap-barH,r.Width-gap*2,barH);Fill(g,b,Color.FromArgb(65,a),barH/2);
                        if(ratio>0)Fill(g,new RectangleF(b.X,b.Y,(float)(b.Width*ratio),b.Height),a,barH/2);
                    }
                }
            }
        }
        string Hit(Point p){for(int i=0;i<Math.Min(rects.Count,names.Length);i++)if(rects[i].Contains(p))return names[i];return null;}
        protected override void OnMouseDown(MouseEventArgs e){base.OnMouseDown(e);if(!editor||e.Button!=MouseButtons.Left)return;dragging=Hit(e.Location);origin=e.Location;if(dragging!=null){Selected=dragging;Capture=true;if(SelectWidget!=null)SelectWidget(dragging);Invalidate();}}
        protected override void OnMouseUp(MouseEventArgs e){base.OnMouseUp(e);if(!editor)return;Capture=false;string target=Hit(e.Location);if(dragging!=null&&target!=null&&target!=dragging&&(Math.Abs(e.X-origin.X)+Math.Abs(e.Y-origin.Y)>5)&&ReorderWidget!=null)ReorderWidget(dragging,target);dragging=null;}
    }
    sealed class Dashboard:Form {
        readonly WidgetCanvas canvas;
        public Dashboard(bool full,VisualStyle style,Dictionary<string,List<double>> history) {
            Text="Portall • Tableau de bord";BackColor=Palette.Bg;StartPosition=FormStartPosition.Manual;
            if(full){FormBorderStyle=FormBorderStyle.None;ShowInTaskbar=false;}
            else {Size=new Size(800,480);StartPosition=FormStartPosition.CenterParent;}
            canvas=new WidgetCanvas(false,style,history){Dock=DockStyle.Fill};Controls.Add(canvas);
            KeyPreview=true;KeyDown+=(s,e)=>{if(e.KeyCode==Keys.Escape)Close();};canvas.DoubleClick+=(s,e)=>Close();
        }
        public void RefreshWidgets(string[] selected,Dictionary<string,string> data,string status){canvas.UpdateData(selected,data);}
    }
    sealed class Studio:Form {
        readonly PcReader pc=new PcReader();readonly System.Windows.Forms.Timer timer=new System.Windows.Forms.Timer {Interval=1000};
        readonly System.Windows.Forms.Timer remoteTimer=new System.Windows.Forms.Timer {Interval=15000};
        readonly TabControl tabs=new TabControl();readonly Label connection=Palette.Label("Écran Portall non détecté",11,true);
        readonly Label helperState=Palette.Label("",10);readonly Label activity=Palette.Label("Détection désactivée",11);
        readonly CheckedListBox widgets=new CheckedListBox();readonly ComboBox profiles=new ComboBox();
        readonly CheckBox detect=new CheckBox {Text="Afficher le nom de l'application active",AutoSize=true,ForeColor=Palette.Ink};
        readonly FlowLayoutPanel dashboardCards=new FlowLayoutPanel();readonly Dictionary<string,Label> live=new Dictionary<string,Label>();
        readonly Dictionary<string,string> data=new Dictionary<string,string>();readonly Dictionary<string,string> serverValues=new Dictionary<string,string>();
        readonly List<ServerCard> servers=new List<ServerCard>();
        readonly ListBox windows=new ListBox {Width=550,Height=260,BackColor=Palette.Card,ForeColor=Palette.Ink,Font=Palette.Font(11)};
        Dashboard panel,preview;string lastApp="—";bool updating;bool closing;
        readonly VisualStyle visual=new VisualStyle();
        readonly Dictionary<string,List<double>> history=new Dictionary<string,List<double>>();
        WidgetCanvas designer;Label selectedLabel,screenLabel;string selectedWidget="CPU";
        static readonly string[] AllWidgets={"CPU","GPU","RAM","VRAM","Disque C:","Réseau","Média","Application active","Unraid","Proxmox","Home Assistant","Horloge"};
        sealed class ServerCard {
            public string Kind;public TextBox Address,Token;public Label Status;public CheckBox Enabled;public bool Busy;
        }
        public Studio() {
            Text="Portall Studio • Design Lab 0.2";Size=new Size(1380,850);MinimumSize=new Size(1050,650);
            StartPosition=FormStartPosition.CenterScreen;BackColor=Palette.Bg;ForeColor=Palette.Ink;Font=Palette.Font(11);
            var side=new FlowLayoutPanel {Dock=DockStyle.Left,Width=166,BackColor=Palette.Side,Padding=new Padding(12),
                FlowDirection=FlowDirection.TopDown,WrapContents=false,AutoScroll=true};
            side.Controls.Add(Palette.Label("PORTALL",23,true));side.Controls.Add(Palette.Label("STUDIO   /   DESIGN LAB",9));
            tabs.Dock=DockStyle.Fill;tabs.Appearance=TabAppearance.FlatButtons;tabs.ItemSize=new Size(0,1);tabs.SizeMode=TabSizeMode.Fixed;
            tabs.Multiline=true;
            foreach(string page in new[]{"Accueil","Widgets","Applications","Audio","Serveurs","Notifications","À propos"}) {
                var b=Palette.Button(page,(s,e)=>{tabs.SelectedIndex=Array.IndexOf(new[]{"Accueil","Widgets","Applications","Audio","Serveurs","Notifications","À propos"},page);});
                b.Width=132;b.Height=43;b.TextAlign=ContentAlignment.MiddleLeft;side.Controls.Add(b);
            }
            side.Controls.Add(Palette.Label("Connexion existante",10));
            var open=Palette.Button("Ouvrir Portall Display",(s,e)=>OpenClient());open.Width=132;side.Controls.Add(open);
            side.Controls.Add(Palette.Label("Aucun pilote installé\npar Studio.",10));
            Controls.Add(tabs);Controls.Add(side);
            BuildHome();BuildWidgets();BuildApps();BuildAudio();BuildServers();BuildNotifications();BuildAbout();tabs.SelectedIndex=1;
            helperState.Text=pc.Start();timer.Tick+=(s,e)=>Tick();timer.Start();
            remoteTimer.Tick+=async(s,e)=>{foreach(var server in servers)if(server.Enabled.Checked)await Poll(server);};remoteTimer.Start();
            FormClosing+=(s,e)=>{closing=true;timer.Stop();remoteTimer.Stop();if(panel!=null)panel.Close();if(preview!=null)preview.Close();pc.Dispose();};
            Tick();
        }
        FlowLayoutPanel Page(string name,string title,string subtitle) {
            var tab=new TabPage(name){BackColor=Palette.Bg,ForeColor=Palette.Ink};
            var p=new FlowLayoutPanel {Dock=DockStyle.Fill,FlowDirection=FlowDirection.TopDown,WrapContents=false,
                AutoScroll=true,Padding=new Padding(20),BackColor=Palette.Bg};
            p.Controls.Add(Palette.Label(title,22,true));p.Controls.Add(Palette.Label(subtitle,11));tab.Controls.Add(p);tabs.TabPages.Add(tab);return p;
        }
        FlowLayoutPanel Row() {return new FlowLayoutPanel {AutoSize=true,WrapContents=true,BackColor=Palette.Bg,Margin=new Padding(3),MaximumSize=new Size(780,0)};}
        void BuildHome() {
            var p=Page("Accueil","Vue d'ensemble","Les données affichées sont réelles lorsqu'elles sont disponibles.");
            p.Controls.Add(connection);p.Controls.Add(helperState);
            var buttons=Row();buttons.Controls.Add(Palette.Button("Afficher sur Portall",(s,e)=>ShowDashboard(true)));
            buttons.Controls.Add(Palette.Button("Aperçu local",(s,e)=>ShowDashboard(false)));
            buttons.Controls.Add(Palette.Button("Fermer le tableau",(s,e)=>{if(panel!=null)panel.Close();}));p.Controls.Add(buttons);
            dashboardCards.Width=740;dashboardCards.Height=330;dashboardCards.WrapContents=true;
            foreach(string n in AllWidgets.Take(8)) {
                var card=new Panel {BackColor=Palette.Card,Width=170,Height=95,Margin=new Padding(5),Padding=new Padding(9)};
                var title=Palette.Label(n,10);title.Dock=DockStyle.Top;title.AutoSize=false;title.Height=24;
                var val=new Label {Text="—",ForeColor=Palette.Ink,Font=Palette.Font(17,true),Dock=DockStyle.Fill,AutoEllipsis=true,TextAlign=ContentAlignment.MiddleLeft};
                card.Controls.Add(val);card.Controls.Add(title);dashboardCards.Controls.Add(card);live[n]=val;
            }
            p.Controls.Add(dashboardCards);p.Controls.Add(Palette.Label("Connexion vidéo/audio : utiliser le client Portall Display déjà installé.",10));
        }
        void BuildWidgets() {
            var tab=new TabPage("Widgets"){BackColor=Palette.Bg,ForeColor=Palette.Ink};tabs.TabPages.Add(tab);
            var top=new FlowLayoutPanel {Dock=DockStyle.Top,Height=92,Padding=new Padding(8),WrapContents=true,BackColor=Palette.Side};
            top.Controls.Add(Palette.Label("ÉDITEUR D'ÉCRAN",18,true));
            profiles.DropDownStyle=ComboBoxStyle.DropDownList;profiles.Width=130;profiles.Items.AddRange(new object[]{"Monitoring","Gaming","Bureau","Serveurs","Tout"});
            top.Controls.Add(profiles);top.Controls.Add(Palette.Button("Aperçu local",(s,e)=>ShowDashboard(false)));
            top.Controls.Add(Palette.Button("Afficher sur Portall",(s,e)=>ShowDashboard(true)));
            top.Controls.Add(Palette.Button("Fermer l'écran",(s,e)=>{if(panel!=null)panel.Close();}));
            screenLabel=Palette.Label("Écran ESP32-P4 • aperçu local",10);top.Controls.Add(screenLabel);
            var body=new TableLayoutPanel {Dock=DockStyle.Fill,ColumnCount=3,RowCount=1,Padding=new Padding(8)};
            body.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute,182));body.ColumnStyles.Add(new ColumnStyle(SizeType.Percent,100));body.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute,200));
            body.RowStyles.Add(new RowStyle(SizeType.Percent,100));
            var library=new FlowLayoutPanel {Dock=DockStyle.Fill,FlowDirection=FlowDirection.TopDown,WrapContents=false,AutoScroll=true,BackColor=Palette.Side,Padding=new Padding(7)};
            library.Controls.Add(Palette.Label("BIBLIOTHÈQUE",13,true));library.Controls.Add(Palette.Label("Cocher pour ajouter",9));
            widgets.Width=164;widgets.Height=290;widgets.CheckOnClick=true;widgets.BackColor=Palette.Card;widgets.ForeColor=Palette.Ink;widgets.Font=Palette.Font(10);widgets.BorderStyle=BorderStyle.None;
            foreach(string n in AllWidgets)widgets.Items.Add(n);
            library.Controls.Add(widgets);
            library.Controls.Add(Palette.Button("Tout retirer",(s,e)=>{for(int j=0;j<widgets.Items.Count;j++)widgets.SetItemChecked(j,false);RefreshDashboards();}));
            library.Controls.Add(Palette.Label("Glisser un widget dans\nl'aperçu pour le déplacer.",9));
            body.Controls.Add(library,0,0);
            designer=new WidgetCanvas(true,visual,history){Dock=DockStyle.Fill,Selected=selectedWidget};
            designer.SelectWidget+=name=>{selectedWidget=name;selectedLabel.Text=name;widgets.SelectedIndex=widgets.Items.IndexOf(name);};
            designer.ReorderWidget+=(from,to)=>{int i=widgets.Items.IndexOf(from),j=widgets.Items.IndexOf(to);if(i<0||j<0||i==j)return;
                object item=widgets.Items[i];widgets.Items.RemoveAt(i);widgets.Items.Insert(j,item);widgets.SetItemChecked(j,true);widgets.SelectedIndex=j;RefreshDashboards();};
            body.Controls.Add(designer,1,0);
            var settings=new FlowLayoutPanel {Dock=DockStyle.Fill,FlowDirection=FlowDirection.TopDown,WrapContents=false,AutoScroll=true,BackColor=Palette.Side,Padding=new Padding(8)};
            settings.Controls.Add(Palette.Label("PERSONNALISATION",12,true));settings.Controls.Add(Palette.Label("Thème",10));
            var theme=new ComboBox {DropDownStyle=ComboBoxStyle.DropDownList,Width=170};theme.Items.AddRange(new object[]{"Prism","Ocean","Sunset","Clair"});theme.SelectedIndex=0;
            theme.SelectedIndexChanged+=(s,e)=>{visual.Theme=(string)theme.SelectedItem;visual.Background=null;visual.Text=null;visual.Accents.Clear();RefreshDashboards();};settings.Controls.Add(theme);
            settings.Controls.Add(Palette.Label("Rendu des capteurs",10));
            var meter=new ComboBox {DropDownStyle=ComboBoxStyle.DropDownList,Width=170};meter.Items.AddRange(new object[]{"Jauges","Barres","Courbes","Valeurs"});meter.SelectedIndex=0;
            meter.SelectedIndexChanged+=(s,e)=>{visual.Meter=(string)meter.SelectedItem;RefreshDashboards();};settings.Controls.Add(meter);
            settings.Controls.Add(Palette.Button("Couleur du fond",(s,e)=>ChooseColor(0)));
            settings.Controls.Add(Palette.Button("Couleur du texte",(s,e)=>ChooseColor(1)));
            settings.Controls.Add(Palette.Label("Widget sélectionné",10));selectedLabel=Palette.Label(selectedWidget,12,true);settings.Controls.Add(selectedLabel);
            settings.Controls.Add(Palette.Button("Couleur du widget",(s,e)=>ChooseColor(2)));
            settings.Controls.Add(Palette.Button("Retirer le widget",(s,e)=>{int j=widgets.Items.IndexOf(selectedWidget);if(j>=0)widgets.SetItemChecked(j,false);RefreshDashboards();}));
            settings.Controls.Add(Palette.Label("Format de l'aperçu",10));
            var format=new ComboBox {DropDownStyle=ComboBoxStyle.DropDownList,Width=170};format.Items.AddRange(new object[]{"Automatique","Paysage 16:10","Portrait 10:16","Ultra-large 32:9"});format.SelectedIndex=0;
            format.SelectedIndexChanged+=(s,e)=>{previewAspect=format.SelectedIndex;RefreshDashboards();};settings.Controls.Add(format);
            body.Controls.Add(settings,2,0);
            tab.Controls.Add(body);tab.Controls.Add(top);
            profiles.SelectedIndexChanged+=(s,e)=>{ApplyProfile((string)profiles.SelectedItem);RefreshDashboards();};
            widgets.ItemCheck+=(s,e)=>{if(IsHandleCreated&&!closing)BeginInvoke((Action)(()=>{if(!closing)RefreshDashboards();}));};
            profiles.SelectedIndex=0;
        }
        int previewAspect;
        double detectedAspect=1.6;
        void ChooseColor(int part) {
            using(var dialog=new ColorDialog {FullOpen=true,Color=part==0?visual.Bg:part==1?visual.Ink:visual.Accent(selectedWidget)}) {
                if(dialog.ShowDialog(this)!=DialogResult.OK)return;
                if(part==0)visual.Background=dialog.Color;else if(part==1)visual.Text=dialog.Color;else visual.Accents[selectedWidget]=dialog.Color;
                RefreshDashboards();
            }
        }
        void ApplyProfile(string p) {
            string[] set=p=="Gaming"?new[]{"CPU","GPU","RAM","VRAM","Média","Réseau","Horloge"}:p=="Bureau"?new[]{"Application active","CPU","RAM","Média","Réseau","Horloge"}:
                p=="Serveurs"?new[]{"Unraid","Proxmox","Home Assistant","Réseau"}:p=="Tout"?AllWidgets:new[]{"CPU","GPU","RAM","VRAM","Disque C:","Réseau"};
            for(int i=0;i<widgets.Items.Count;i++)widgets.SetItemChecked(i,set.Contains((string)widgets.Items[i]));
        }
        void Move(int dir) {
            int i=widgets.SelectedIndex,j=i+dir;if(i<0||j<0||j>=widgets.Items.Count)return;
            object item=widgets.Items[i];bool check=widgets.GetItemChecked(i);widgets.Items.RemoveAt(i);widgets.Items.Insert(j,item);widgets.SetItemChecked(j,check);widgets.SelectedIndex=j;
        }
        void BuildApps() {
            var p=Page("Applications","Applications Windows","Liste locale des fenêtres ouvertes ; aucune capture du bureau principal.");
            p.Controls.Add(detect);p.Controls.Add(activity);p.Controls.Add(windows);
            p.Controls.Add(Palette.Button("Actualiser les applications",(s,e)=>RefreshApps()));
            p.Controls.Add(Palette.Label("Pour déplacer une fenêtre : sélectionner la fenêtre Windows puis Win+Maj+Flèche.",10));
            RefreshApps();
        }
        void RefreshApps() {
            windows.Items.Clear();foreach(var proc in Process.GetProcesses())using(proc)try {
                if(proc.MainWindowHandle!=IntPtr.Zero)windows.Items.Add(proc.ProcessName);
            }catch(InvalidOperationException){}catch(System.ComponentModel.Win32Exception){}
        }
        void BuildAudio() {
            var p=Page("Audio","Multimédia et audio","Contrôles du lecteur Windows via l'assistant existant ; routage indépendant dans Portall Display.");
            var row=Row();foreach(var x in new[]{"previous","playpause","next"}) {string command=x;row.Controls.Add(Palette.Button(x=="previous"?"Précédent":x=="next"?"Suivant":"Lecture / pause",(s,e)=>Media("media "+command)));}p.Controls.Add(row);
            p.Controls.Add(Palette.Button("Ouvrir le routage audio",(s,e)=>OpenClient()));
            p.Controls.Add(Palette.Label("Studio ne modifie pas la sortie sonore du système ni le pilote audio.",10));
        }
        void Media(string c) {if(!pc.Send(c))MessageBox.Show(this,"Assistant PC indisponible. Installer le client Portall compatible.","Portall Studio");}
        void BuildServers() {
            var p=Page("Serveurs","Connecteurs de supervision","Lecture seule • HTTPS vérifié • Jetons non enregistrés.");
            foreach(var kind in new[]{"Unraid","Proxmox","Home Assistant"}) {
                p.Controls.Add(Palette.Label(kind,16,true));
                var c=new ServerCard {Kind=kind,Address=Palette.Entry(kind=="Proxmox"?"https://proxmox.local:8006":"https://"),Token=Palette.Entry("",true),
                    Status=Palette.Label("Non configuré"),Enabled=new CheckBox {Text="Actualiser toutes les 15 secondes",AutoSize=true,ForeColor=Palette.Ink}};
                servers.Add(c);p.Controls.Add(c.Address);
                p.Controls.Add(Palette.Label(kind=="Proxmox"?"Jeton : utilisateur@realm!nom=secret":"Clé API / jeton de lecture",10));
                p.Controls.Add(c.Token);var row=Row();row.Controls.Add(Palette.Button("Tester / actualiser",async(s,e)=>await Poll(c)));row.Controls.Add(c.Enabled);p.Controls.Add(row);p.Controls.Add(c.Status);
            }
        }
        async Task Poll(ServerCard c) {
            if(c.Busy||closing)return;c.Busy=true;c.Status.Text="Connexion...";
            try {var d=await Api.Read(c.Kind,c.Address.Text,c.Token.Text);if(closing)return;
                string msg=Api.Summary(c.Kind,d);serverValues[c.Kind]=msg;c.Status.Text=msg;}
            catch(Exception e) {if(!closing){serverValues.Remove(c.Kind);c.Status.Text="Indisponible : "+(e is ArgumentException||e is InvalidOperationException?e.Message:e.GetType().Name);}}
            finally {c.Busy=false;}
        }
        void BuildNotifications() {
            var p=Page("Notifications","Notifications Windows","La lecture des notifications système nécessite une intégration Windows avec autorisation.");
            p.Controls.Add(Palette.Label("Non implémentée dans ce prototype portable.",14,true));
            p.Controls.Add(Palette.Label("Le nom de l'application active est disponible dans Applications.\r\nAucun message Discord, Outlook ou autre n'est lu sans autorisation.",11));
        }
        void BuildAbout() {
            var p=Page("À propos","Portall Studio 0.2","Prototype indépendant • Windows 11 x64 • aucun changement de l'add-on.");
            p.Controls.Add(Palette.Label("Données GPU, VRAM, réseau et média : assistant PortallMonitor installé.\r\nCPU/RAM : collecte Windows locale en secours.\r\nServeurs : APIs de lecture, validation TLS Windows obligatoire.\r\nPas de température, FPS en jeu, notifications natives ni widgets tiers Windows dans cette version.",11));
            p.Controls.Add(Palette.Label("Le tableau plein écran cible uniquement un moniteur PTL0001 actif,\r\nindépendant et non primaire. Aucun écran physique n'est capturé.",11));
        }
        void OpenClient() {
            string path=PcReader.Installed("PortallDisplay.exe");
            if(!File.Exists(path)){MessageBox.Show(this,"Client Portall Display introuvable. Installer votre version actuelle compatible.","Portall Studio");return;}
            try {var existing=Process.GetProcessesByName("PortallDisplay");bool found=existing.Length>0;foreach(var e in existing)e.Dispose();
                if(found){MessageBox.Show(this,"Portall Display est déjà lancé. Utiliser son icône près de l'horloge Windows.","Portall Studio");return;}Process.Start(path);
            }catch(Exception e){MessageBox.Show(this,e.Message,"Portall Studio");}
        }
        void ShowDashboard(bool full) {
            var d=full?panel:preview;if(d!=null&&!d.IsDisposed){d.Activate();return;}
            DisplayTarget.Target target=null;
            if(full){target=DisplayTarget.Find();if(target==null){MessageBox.Show(this,"Connectez Portall Display en mode Étendre. Aucun écran PTL0001 indépendant détecté.","Portall Studio");return;}}
            d=new Dashboard(full,visual,history);if(full){panel=d;d.Bounds=target.Bounds;d.Show();d.Bounds=target.Bounds;}
            else {preview=d;d.Show(this);}
            RefreshDashboards();
        }
        public static string Percent(double d){return double.IsNaN(d)?"—":Math.Round(d).ToString(CultureInfo.CurrentCulture)+" %";}
        static string Pair(Dictionary<string,object> d,string k) {
            var a=Json.Array(d,k);if(a.Length<2)return "—";double used=Json.Num(a[0]),total=Json.Num(a[1]);
            if(double.IsNaN(used)||double.IsNaN(total)||total<=0)return "—";
            return (used/1073741824).ToString("0.0")+" / "+(total/1073741824).ToString("0.0")+" Gio";
        }
        void Tick() {
            if(closing||updating)return;updating=true;
            try {
                var d=pc.Snapshot();data["CPU"]=Percent(Json.Number(d,"cpu"));data["GPU"]=Percent(Json.Number(d,"gpu"));
                data["RAM"]=Pair(d,"ram");data["VRAM"]=Pair(d,"vram");
                try {var drive=new DriveInfo(Path.GetPathRoot(Environment.SystemDirectory));data["Disque C:"]=Percent(100.0*(drive.TotalSize-drive.AvailableFreeSpace)/drive.TotalSize);}catch(Exception){data["Disque C:"]="—";}
                var net=Json.Array(d,"net");data["Réseau"]=net.Length>=2?(Json.Num(net[0])*8/1000000).ToString("0.0")+" ↓ / "+(Json.Num(net[1])*8/1000000).ToString("0.0")+" ↑ Mb/s":"—";
                var media=Json.Map(d,"media");data["Média"]=media==null?"Aucune session":Json.Str(media,"title")+"\r\n"+Json.Str(media,"artist");
                if(detect.Checked) {
                    uint pid;Native.GetWindowThreadProcessId(Native.GetForegroundWindow(),out pid);
                    if(pid!=0&&pid!=Process.GetCurrentProcess().Id)try {using(var p=Process.GetProcessById((int)pid))lastApp=p.ProcessName;}catch(ArgumentException){}catch(InvalidOperationException){}
                    activity.Text=lastApp;data["Application active"]=lastApp;
                }else{lastApp="—";activity.Text="Détection désactivée";data["Application active"]="Désactivée";}
                data["Horloge"]=DateTime.Now.ToString("HH:mm:ss");
                foreach(var c in servers){string v;data[c.Kind]=serverValues.TryGetValue(c.Kind,out v)?v:"Non connecté";}
                foreach(var n in new[]{"CPU","GPU","RAM","VRAM","Disque C:"}) {
                    double v=WidgetCanvas.Measurement(data[n]);if(double.IsNaN(v))continue;
                    List<double> samples;if(!history.TryGetValue(n,out samples)){samples=new List<double>();history[n]=samples;}
                    samples.Add(v);if(samples.Count>60)samples.RemoveAt(0);
                }
                foreach(var entry in live)entry.Value.Text=data[entry.Key];
                var target=DisplayTarget.Find();
                connection.Text=target==null?"Écran Portall non détecté":"Portall connecté • "+target.Bounds.Width+" × "+target.Bounds.Height;
                connection.ForeColor=target==null?Palette.Warn:Palette.Good;
                if(target!=null)detectedAspect=(double)target.Bounds.Width/target.Bounds.Height;
                if(screenLabel!=null)screenLabel.Text=connection.Text;
                if(panel!=null&&!panel.IsDisposed){if(target==null)panel.Close();else if(panel.Bounds!=target.Bounds)panel.Bounds=target.Bounds;}
                RefreshDashboards();
            }finally{updating=false;}
        }
        void RefreshDashboards() {
            var chosen=widgets.CheckedItems.Cast<string>().ToArray();
            if(designer!=null){designer.Aspect=previewAspect==1?1.6:previewAspect==2 ? 0.625 : previewAspect==3 ? 32.0/9 : detectedAspect;designer.UpdateData(chosen,data);}
            if(panel!=null&&!panel.IsDisposed)panel.RefreshWidgets(chosen,data,"Écran Portall");
            if(preview!=null&&!preview.IsDisposed)preview.RefreshWidgets(chosen,data,"Aperçu local");
        }
    }
}
