using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Diagnostics.Eventing.Reader;
using System.Drawing;
using System.IO;
using System.Management;
using System.Security.Principal;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;
using System.Runtime.InteropServices;

internal sealed class PortallDiagnostics : Form {
    readonly TextBox report = new TextBox { Multiline=true,ReadOnly=true,ScrollBars=ScrollBars.Both,WordWrap=false,Dock=DockStyle.Fill };
    readonly Button scan = new Button {Text="Analyser",AutoSize=true};
    readonly Button copy = new Button {Text="Copier le rapport",AutoSize=true,Enabled=false};
    readonly Button save = new Button {Text="Enregistrer",AutoSize=true,Enabled=false};
    readonly Button display = new Button {Text="Parametres d'affichage",AutoSize=true};
    readonly Label state = new Label {Text="Fermez Portall Display avant le test.",AutoSize=true};
    const string Device = @"SWD\PORTALLVIRTUALDISPLAY\PORTALLVIRTUALDISPLAY";
    static string InstallDir {get {return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles),"Portall Display");}}
    PortallDiagnostics() {
        Text="Portall - Diagnostic ecran Windows"; Size=new Size(850,580); MinimumSize=new Size(620,380); StartPosition=FormStartPosition.CenterScreen;
        var top=new FlowLayoutPanel {Dock=DockStyle.Top,AutoSize=true,Padding=new Padding(8)};
        top.Controls.Add(scan);top.Controls.Add(copy);top.Controls.Add(save);top.Controls.Add(display);top.Controls.Add(state);
        Controls.Add(report);Controls.Add(top);
        scan.Click+=async(s,e)=>{
            scan.Enabled=false;copy.Enabled=false;save.Enabled=false;state.Text="Analyse en cours (15 secondes environ)...";
            report.Text="";
            try {report.Text=await Task.Run(()=>Collect());}
            catch(Exception ex){report.Text="Diagnostic error: "+ex.Message;}
            finally {scan.Enabled=true;copy.Enabled=true;save.Enabled=true;state.Text="Analyse terminee.";}
        };
        copy.Click+=(s,e)=>{if(report.TextLength!=0)Clipboard.SetText(report.Text);};
        save.Click+=(s,e)=>{using(var dialog=new SaveFileDialog {FileName="Portall-diagnostic.txt",Filter="Text|*.txt"})if(dialog.ShowDialog()==DialogResult.OK)File.WriteAllText(dialog.FileName,report.Text,Encoding.UTF8);};
        display.Click+=(s,e)=>Process.Start(new ProcessStartInfo("ms-settings:display"){UseShellExecute=true});
    }
    [StructLayout(LayoutKind.Sequential,CharSet=CharSet.Unicode)]
    struct DD {
        public int cb;
        [MarshalAs(UnmanagedType.ByValTStr,SizeConst=32)] public string Name;
        [MarshalAs(UnmanagedType.ByValTStr,SizeConst=128)] public string Description;
        public uint Flags;
        [MarshalAs(UnmanagedType.ByValTStr,SizeConst=128)] public string Id;
        [MarshalAs(UnmanagedType.ByValTStr,SizeConst=128)] public string Key;
    }
    [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern bool EnumDisplayDevices(string name,uint index,ref DD data,uint flags);
    static DD NewDD(){var d=new DD();d.cb=Marshal.SizeOf(typeof(DD));return d;}
    static void Displays(StringBuilder b){
        for(uint i=0;i<64;i++){
            var a=NewDD();if(!EnumDisplayDevices(null,i,ref a,0))break;
            b.AppendLine("Adapter "+a.Name+" | "+a.Description+" | flags=0x"+a.Flags.ToString("X")+" | "+a.Id);
            for(uint j=0;j<64;j++){
                var m=NewDD();if(!EnumDisplayDevices(a.Name,j,ref m,0))break;
                b.AppendLine("  Monitor "+m.Name+" | "+m.Description+" | flags=0x"+m.Flags.ToString("X")+" | "+m.Id);
            }
        }
        foreach(var s in Screen.AllScreens)b.AppendLine("Screen "+s.DeviceName+" "+s.Bounds+" primary="+s.Primary);
    }
    static string Value(ManagementBaseObject o,string key){object v=o[key];return v==null?"":Convert.ToString(v);}
    static void Wmi(StringBuilder b,string title,string query,string[] fields){
        b.AppendLine("\r\n"+title);
        try{
            using(var s=new ManagementObjectSearcher(query))
            using(var results=s.Get())foreach(ManagementObject o in results){
                using(o){foreach(string f in fields)b.AppendLine("  "+f+" = "+Value(o,f));b.AppendLine("");}
            }
        }catch(Exception e){b.AppendLine("  unavailable: "+e.Message);}
    }
    static void Snapshot(StringBuilder b,string title){
        b.AppendLine("\r\n=== "+title+" ===");
        Displays(b);
        Wmi(b,"Portall PnP device","SELECT Name,DeviceID,Status,ConfigManagerErrorCode,Service FROM Win32_PnPEntity WHERE Name LIKE '%Portall%'",new[]{"Name","DeviceID","Status","ConfigManagerErrorCode","Service"});
        Wmi(b,"Installed Portall driver","SELECT DeviceName,InfName,DriverVersion,DriverDate,DriverProviderName,IsSigned FROM Win32_PnPSignedDriver WHERE DeviceName LIKE '%Portall%'",new[]{"DeviceName","InfName","DriverVersion","DriverDate","DriverProviderName","IsSigned"});
        Wmi(b,"Monitor PnP devices","SELECT Name,DeviceID,Status,ConfigManagerErrorCode FROM Win32_PnPEntity WHERE PNPClass='Monitor'",new[]{"Name","DeviceID","Status","ConfigManagerErrorCode"});
    }
    static void Events(StringBuilder b,string channel,DateTime since){
        b.AppendLine("\r\nEvents: "+channel);
        try{
            string xpath="*[System[TimeCreated[timediff(@SystemTime) <= 900000]]]";
            var query=new EventLogQuery(channel,PathType.LogName,xpath){ReverseDirection=true};
            using(var reader=new EventLogReader(query)){
                int printed=0;
                for(int i=0;i<300&&printed<25;i++){
                    using(var evt=reader.ReadEvent()){
                        if(evt==null)break;
                        if(evt.TimeCreated.HasValue&&evt.TimeCreated.Value<since)break;
                        string description;
                        try{description=evt.FormatDescription()??"";}catch{description="";}
                        string xml=evt.ToXml();
                        if(xml.IndexOf("Portall",StringComparison.OrdinalIgnoreCase)<0 &&
                           description.IndexOf("Portall",StringComparison.OrdinalIgnoreCase)<0 &&
                           xml.IndexOf("IddCx",StringComparison.OrdinalIgnoreCase)<0 &&
                           description.IndexOf("IddCx",StringComparison.OrdinalIgnoreCase)<0)continue;
                        b.AppendLine(evt.TimeCreated+" "+evt.ProviderName+" ID="+evt.Id+" "+description);
                        if(String.IsNullOrEmpty(description))b.AppendLine(xml);
                        printed++;
                    }
                }
                if(printed==0)b.AppendLine("No matching events available.");
            }
        }catch(Exception ex){b.AppendLine("Unavailable: "+ex.Message);}
    }
    static string Collect(){
        var b=new StringBuilder();
        b.AppendLine("PORTALL DISPLAY - diagnostic 1");
        b.AppendLine("Architecture: "+Environment.GetEnvironmentVariable("PROCESSOR_ARCHITECTURE"));
        b.AppendLine("Administrator: "+new WindowsPrincipal(WindowsIdentity.GetCurrent()).IsInRole(WindowsBuiltInRole.Administrator));
        Wmi(b,"Windows version","SELECT Caption,Version,BuildNumber FROM Win32_OperatingSystem",new[]{"Caption","Version","BuildNumber"});
        b.AppendLine("UTC "+DateTime.UtcNow.ToString("o"));
        Snapshot(b,"BEFORE");
        string helper=Path.Combine(InstallDir,"PortallMonitor.exe");
        // Never run a user-writable legacy helper from an elevated diagnostic.
        Process own=null;
        var output=new StringBuilder();
        DateTime since=DateTime.Now.AddMinutes(-10);
        try{
            if(Process.GetProcessesByName("PortallMonitor").Length!=0)b.AppendLine("Existing helper is running; will not stop or replace it.");
            else if(!new WindowsPrincipal(WindowsIdentity.GetCurrent()).IsInRole(WindowsBuiltInRole.Administrator))b.AppendLine("SwDeviceCreate requires administrator access. Close this diagnostic and use Run as administrator.");
            else if(!File.Exists(helper))b.AppendLine("Helper not found: "+helper);
            else{
                b.AppendLine("Starting helper: "+helper);
                own=new Process {StartInfo=new ProcessStartInfo(helper,"--parent "+Process.GetCurrentProcess().Id){
                    UseShellExecute=false,CreateNoWindow=true,RedirectStandardOutput=true,RedirectStandardError=true}};
                own.OutputDataReceived+=(s,e)=>{if(e.Data!=null)lock(output)output.AppendLine(e.Data);};
                own.ErrorDataReceived+=(s,e)=>{if(e.Data!=null)lock(output)output.AppendLine(e.Data);};
                own.Start();own.BeginOutputReadLine();own.BeginErrorReadLine();
            }
            // Keep the software device alive throughout the snapshot.
            Thread.Sleep(15000);
            if(own!=null)b.AppendLine(own.HasExited?"Helper exit="+own.ExitCode:"Helper remains running");
            Snapshot(b,"AFTER 15 SECONDS");
            Events(b,"Microsoft-Windows-DriverFrameworks-UserMode/Operational",since);
            Events(b,"Microsoft-Windows-Kernel-PnP/Configuration",since);
            Events(b,"System",since);
        }catch(Exception e){b.AppendLine("Test error: "+e.Message);}
        finally{
            if(own!=null){
                try{if(!own.HasExited)own.Kill();own.WaitForExit();}catch(Exception e){b.AppendLine("Helper cleanup: "+e.Message);}
                own.Dispose();
            }
            lock(output)b.AppendLine("Helper output:\r\n"+output.ToString());
        }
        return b.ToString();
    }
    [STAThread] static int Main(string[] args){
        if(args.Length==1&&args[0]=="--self-test"){
            var b=new StringBuilder();Displays(b);return 0;
        }
        Application.EnableVisualStyles();Application.Run(new PortallDiagnostics());return 0;
    }
}
