using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Windows.Forms;
using System.Threading;

internal sealed class PortallApp : Form {
    readonly TextBox host=new TextBox {Text="192.168.1.30",Width=180};
    readonly Button connect=new Button {Text="Connecter",AutoSize=true};
    readonly Button stop=new Button {Text="Deconnecter",AutoSize=true,Enabled=false};
    readonly Button settings=new Button {Text="Parametres d'affichage",AutoSize=true};
    readonly Button audioButton=new Button {Text="Tester le son",AutoSize=true,Enabled=false};
    readonly CheckBox forget=new CheckBox {Text="Nouvel appairage",AutoSize=true};
    readonly TextBox log=new TextBox {Multiline=true,ReadOnly=true,ScrollBars=ScrollBars.Vertical,Dock=DockStyle.Fill};
    Process worker, audioTest;
    bool videoActive;
    readonly NotifyIcon tray=new NotifyIcon();
    readonly ToolStripMenuItem trayConnect=new ToolStripMenuItem("Connecter");
    readonly ToolStripMenuItem trayDisconnect=new ToolStripMenuItem("Deconnecter");
    PortallApp() {
        Text="Portall Display"; Icon=Icon.ExtractAssociatedIcon(Application.ExecutablePath); Size=new Size(650,380); MinimumSize=new Size(540,300); StartPosition=FormStartPosition.CenterScreen;
        var top=new FlowLayoutPanel {Dock=DockStyle.Top,AutoSize=true,Padding=new Padding(8)};
        top.Controls.Add(new Label {Text="Serveur Portall",AutoSize=true,Margin=new Padding(3,8,3,3)});
        top.Controls.Add(host);top.Controls.Add(connect);top.Controls.Add(stop);top.Controls.Add(settings);top.Controls.Add(audioButton);top.Controls.Add(forget);
        Controls.Add(log);Controls.Add(top);
        connect.Click+=(s,e)=>StartConnection();stop.Click+=(s,e)=>Disconnect();
        audioButton.Click+=(s,e)=>StartAudioTest();
        settings.Click+=(s,e)=>Process.Start(new ProcessStartInfo("ms-settings:display"){UseShellExecute=true});
        tray.Icon=Icon;tray.Text="Portall Display - deconnecte";tray.Visible=true;
        var menu=new ContextMenuStrip();
        menu.Items.Add("Ouvrir Portall Display",null,(s,e)=>RestoreWindow());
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
    void StartConnection() {
        if(worker!=null)return;
        string h=host.Text.Trim();
        if(Uri.CheckHostName(h)==UriHostNameType.Unknown){MessageBox.Show("Adresse IP ou nom de serveur invalide.");return;}
        try {
            var p=new Process {StartInfo=new ProcessStartInfo(Application.ExecutablePath,"--worker "+h+(forget.Checked?" --forget":"")) {
                UseShellExecute=false,CreateNoWindow=true,RedirectStandardInput=true,RedirectStandardOutput=true,RedirectStandardError=true
            },EnableRaisingEvents=true};
            worker=p;connect.Enabled=false;stop.Enabled=true;host.Enabled=false;forget.Enabled=false;trayConnect.Enabled=false;trayDisconnect.Enabled=true;tray.Text="Portall Display - connexion";
            p.OutputDataReceived+=(s,e)=>Receive(p,e.Data);
            p.ErrorDataReceived+=(s,e)=>Receive(p,e.Data);
            p.Exited+=(s,e)=>{try{p.WaitForExit();}catch(InvalidOperationException){}if(!IsDisposed&&IsHandleCreated)BeginInvoke((Action)(()=>{if(worker==p){log.AppendText("Connexion terminee.\r\n");Reset();}}));};
            p.Start();p.BeginOutputReadLine();p.BeginErrorReadLine();
        }catch(Exception e){MessageBox.Show(e.Message);Disconnect();}
    }
    void Receive(Process p,string line) {
        if(line==null||IsDisposed||!IsHandleCreated)return;
        BeginInvoke((Action)(()=>{
            if(worker!=p)return;
            log.AppendText(line+"\r\n");
            if(line.StartsWith("En veille",StringComparison.Ordinal)){tray.Text="Portall Display - en veille";videoActive=false;StopAudioTest();}
            if(line.StartsWith("Ecran secondaire actif",StringComparison.Ordinal)){tray.Text="Portall Display - actif";videoActive=true;audioButton.Enabled=audioTest==null;}
            if(line.StartsWith("Code: ",StringComparison.Ordinal)) {
                RestoreWindow();
                bool ok=MessageBox.Show("Code : "+line.Substring(6)+"\r\n\r\nComparez avec votre ecran Portall. Les deux codes sont-ils identiques ?","Appairage Portall",MessageBoxButtons.YesNo,MessageBoxIcon.Question,MessageBoxDefaultButton.Button2)==DialogResult.Yes;
                try{if(!p.HasExited){p.StandardInput.WriteLine(ok?"o":"n");p.StandardInput.Flush();}}catch(IOException){}
            }
        }));
    }
    void StartAudioTest(){
        if(!videoActive||worker==null||audioTest!=null)return;
        var p=new Process {StartInfo=new ProcessStartInfo(Application.ExecutablePath,"--audio-test "+host.Text.Trim()){
            UseShellExecute=false,CreateNoWindow=true,RedirectStandardOutput=true,RedirectStandardError=true
        },EnableRaisingEvents=true};
        audioTest=p;audioButton.Enabled=false;
        p.OutputDataReceived+=(s,e)=>AudioLog(p,e.Data);
        p.ErrorDataReceived+=(s,e)=>AudioLog(p,e.Data);
        p.Exited+=(s,e)=>{
            try{p.WaitForExit();}catch(InvalidOperationException){}
            if(!IsDisposed&&IsHandleCreated)BeginInvoke((Action)(()=>{
                if(audioTest==p){audioTest=null;p.Dispose();audioButton.Enabled=videoActive&&worker!=null;}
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
        audioButton.Enabled=videoActive&&worker!=null;
    }
    void Reset(){videoActive=false;StopAudioTest();var p=worker;worker=null;if(p!=null)p.Dispose();connect.Enabled=true;stop.Enabled=false;host.Enabled=true;forget.Enabled=true;trayConnect.Enabled=true;trayDisconnect.Enabled=false;tray.Text="Portall Display - deconnecte";}
    void Disconnect(){var p=worker;if(p!=null){try{if(!p.HasExited)p.Kill();}catch(InvalidOperationException){}Reset();}}
    [STAThread] static int Main(string[] args){
        if(args.Length==1&&args[0]=="--self-test"){PortallDisplay.SelfTest();return 0;}
        if(args.Length==2&&args[0]=="--audio-test"){
            Console.SetOut(new StreamWriter(Console.OpenStandardOutput()){AutoFlush=true});
            Console.SetError(new StreamWriter(Console.OpenStandardError()){AutoFlush=true});
            try{PortallDisplay.AudioTest(args[1]);return 0;}
            catch(Exception e){Console.Error.WriteLine("Audio: "+e.Message);return 1;}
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
