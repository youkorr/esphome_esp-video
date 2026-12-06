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
    sealed class Dashboard:Form {
        readonly TableLayoutPanel tiles=new TableLayoutPanel();
        readonly Label header,footer;readonly List<Label> values=new List<Label>();
        string[] names=new string[0];bool fullscreen;
        public Dashboard(bool full) {
            fullscreen=full;Text="Portall • Tableau de bord";BackColor=Palette.Bg;ForeColor=Palette.Ink;
            Font=Palette.Font(11);StartPosition=FormStartPosition.Manual;DoubleBuffered=true;
            if(full) {FormBorderStyle=FormBorderStyle.None;ShowInTaskbar=false;}
            else {Size=new Size(800,480);StartPosition=FormStartPosition.CenterParent;}
            header=Palette.Label("PORTALL  /  STUDIO",16,true);header.Dock=DockStyle.Top;header.AutoSize=false;header.Height=48;
            footer=Palette.Label("Échap pour fermer",10);footer.Dock=DockStyle.Bottom;footer.AutoSize=false;footer.Height=28;
            tiles.Dock=DockStyle.Fill;tiles.Padding=new Padding(12);Controls.Add(tiles);Controls.Add(footer);Controls.Add(header);
            KeyPreview=true;KeyDown+=(s,e)=>{if(e.KeyCode==Keys.Escape)Close();};
            header.DoubleClick+=(s,e)=>Close();
        }
        public void RefreshWidgets(string[] selected,Dictionary<string,string> data,string status) {
            if(!names.SequenceEqual(selected)) {
                tiles.SuspendLayout();while(tiles.Controls.Count>0)tiles.Controls[0].Dispose();
                values.Clear();tiles.ColumnStyles.Clear();tiles.RowStyles.Clear();
                names=(string[])selected.Clone();int cols=names.Length>4?3:2,rows=Math.Max(1,(names.Length+cols-1)/cols);
                if(ClientSize.Width<ClientSize.Height){cols=2;rows=Math.Max(1,(names.Length+1)/2);}
                tiles.ColumnCount=cols;tiles.RowCount=rows;
                for(int c=0;c<cols;c++)tiles.ColumnStyles.Add(new ColumnStyle(SizeType.Percent,100f/cols));
                for(int r=0;r<rows;r++)tiles.RowStyles.Add(new RowStyle(SizeType.Percent,100f/rows));
                for(int j=0;j<names.Length;j++) {
                    var p=new Panel {BackColor=Palette.Card,Dock=DockStyle.Fill,Margin=new Padding(5),Padding=new Padding(12)};
                    var label=Palette.Label(names[j].ToUpperInvariant(),10);label.Dock=DockStyle.Top;label.AutoSize=false;label.Height=26;
                    var value=new Label {Text="—",Dock=DockStyle.Fill,Font=Palette.Font(18,true),ForeColor=Palette.Ink,
                        TextAlign=ContentAlignment.MiddleLeft,AutoEllipsis=true};
                    p.Controls.Add(value);p.Controls.Add(label);tiles.Controls.Add(p,j%cols,j/cols);values.Add(value);
                }
                tiles.ResumeLayout();
            }
            for(int j=0;j<names.Length;j++) {string v;values[j].Text=data.TryGetValue(names[j],out v)?v:"—";}
            header.Text="  PORTALL  /  "+DateTime.Now.ToString("HH:mm")+"     "+DateTime.Now.ToString("ddd d MMM");
            footer.Text="  "+status+"     •     Échap pour fermer";
        }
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
        static readonly string[] AllWidgets={"CPU","GPU","RAM","VRAM","Disque C:","Réseau","Média","Application active","Unraid","Proxmox","Home Assistant"};
        sealed class ServerCard {
            public string Kind;public TextBox Address,Token;public Label Status;public CheckBox Enabled;public bool Busy;
        }
        public Studio() {
            Text="Portall Studio • Aperçu expérimental 0.1";Size=new Size(1150,770);MinimumSize=new Size(900,620);
            StartPosition=FormStartPosition.CenterScreen;BackColor=Palette.Bg;ForeColor=Palette.Ink;Font=Palette.Font(11);
            var side=new FlowLayoutPanel {Dock=DockStyle.Left,Width=205,BackColor=Palette.Side,Padding=new Padding(12),
                FlowDirection=FlowDirection.TopDown,WrapContents=false,AutoScroll=true};
            side.Controls.Add(Palette.Label("PORTALL",23,true));side.Controls.Add(Palette.Label("STUDIO   /   PREVIEW",10));
            tabs.Dock=DockStyle.Fill;tabs.Appearance=TabAppearance.FlatButtons;tabs.ItemSize=new Size(0,1);tabs.SizeMode=TabSizeMode.Fixed;
            tabs.Multiline=true;
            foreach(string page in new[]{"Accueil","Widgets","Applications","Audio","Serveurs","Notifications","À propos"}) {
                var b=Palette.Button(page,(s,e)=>{tabs.SelectedIndex=Array.IndexOf(new[]{"Accueil","Widgets","Applications","Audio","Serveurs","Notifications","À propos"},page);});
                b.Width=172;b.Height=43;b.TextAlign=ContentAlignment.MiddleLeft;side.Controls.Add(b);
            }
            side.Controls.Add(Palette.Label("Connexion existante",10));
            var open=Palette.Button("Ouvrir Portall Display",(s,e)=>OpenClient());open.Width=172;side.Controls.Add(open);
            side.Controls.Add(Palette.Label("Aucun pilote installé\npar Studio.",10));
            Controls.Add(tabs);Controls.Add(side);
            BuildHome();BuildWidgets();BuildApps();BuildAudio();BuildServers();BuildNotifications();BuildAbout();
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
            var p=Page("Widgets","Composer mon écran","Choisir un profil, puis les widgets et leur ordre d'affichage.");
            profiles.DropDownStyle=ComboBoxStyle.DropDownList;profiles.Width=250;profiles.Items.AddRange(new object[]{"Monitoring","Gaming","Bureau","Serveurs","Tout"});p.Controls.Add(profiles);
            widgets.Width=500;widgets.Height=280;widgets.CheckOnClick=true;widgets.BackColor=Palette.Card;widgets.ForeColor=Palette.Ink;widgets.Font=Palette.Font(12);
            foreach(string n in AllWidgets)widgets.Items.Add(n);
            p.Controls.Add(widgets);
            profiles.SelectedIndexChanged+=(s,e)=>ApplyProfile((string)profiles.SelectedItem);
            profiles.SelectedIndex=0;
            var row=Row();row.Controls.Add(Palette.Button("Monter",(s,e)=>Move(-1)));row.Controls.Add(Palette.Button("Descendre",(s,e)=>Move(1)));row.Controls.Add(Palette.Button("Aperçu",(s,e)=>ShowDashboard(false)));row.Controls.Add(Palette.Button("Afficher",(s,e)=>ShowDashboard(true)));p.Controls.Add(row);
            p.Controls.Add(Palette.Label("Les changements sont appliqués au tableau ouvert à la prochaine actualisation.",10));
        }
        void ApplyProfile(string p) {
            string[] set=p=="Gaming"?new[]{"CPU","GPU","RAM","VRAM","Média","Réseau"}:p=="Bureau"?new[]{"Application active","CPU","RAM","Média","Réseau"}:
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
            var p=Page("À propos","Portall Studio 0.1","Prototype indépendant • Windows 11 x64 • aucun changement de l'add-on.");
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
            d=new Dashboard(full);if(full){panel=d;d.Bounds=target.Bounds;d.Show();d.Bounds=target.Bounds;}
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
                foreach(var c in servers){string v;data[c.Kind]=serverValues.TryGetValue(c.Kind,out v)?v:"Non connecté";}
                foreach(var entry in live)entry.Value.Text=data[entry.Key];
                var target=DisplayTarget.Find();
                connection.Text=target==null?"Écran Portall non détecté":"Portall connecté • "+target.Bounds.Width+" × "+target.Bounds.Height;
                connection.ForeColor=target==null?Palette.Warn:Palette.Good;
                if(panel!=null&&!panel.IsDisposed){if(target==null)panel.Close();else if(panel.Bounds!=target.Bounds)panel.Bounds=target.Bounds;}
                RefreshDashboards();
            }finally{updating=false;}
        }
        void RefreshDashboards() {
            var chosen=widgets.CheckedItems.Cast<string>().ToArray();
            if(panel!=null&&!panel.IsDisposed)panel.RefreshWidgets(chosen,data,"Écran Portall");
            if(preview!=null&&!preview.IsDisposed)preview.RefreshWidgets(chosen,data,"Aperçu local");
        }
    }
}
