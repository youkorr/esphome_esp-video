using System;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Diagnostics;
using System.Security.Cryptography;
using System.Security.Cryptography.X509Certificates;
using System.Security.Cryptography.Pkcs;
using System.Security.Principal;
using System.Text.RegularExpressions;
using System.Windows.Forms;
using Microsoft.Win32;
using System.Collections.Generic;

internal static class Setup {
    static readonly string Target = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), "Portall Display");
    static readonly string SystemDir = Environment.SystemDirectory;
    static readonly string[] Names = {"PortallDevelopment.cer","PortallVirtualDisplay.cat","PortallVirtualDisplay.inf","PortallVirtualDisplay.dll","PortallMonitor.exe","PortallDisplay.exe","LICENSE-MS-PL.txt"};
    static string ReadOutput(Process p) {
        string s = p.StandardOutput.ReadToEnd();
        p.WaitForExit();
        if(p.ExitCode != 0 && p.ExitCode != 3010) throw new Exception("Windows error "+p.ExitCode+"\r\n"+s);
        return s;
    }
    static string Run(string exe,string args) {
        using(var p = Process.Start(new ProcessStartInfo(Path.Combine(SystemDir,exe),args) {
            UseShellExecute=false, CreateNoWindow=true, RedirectStandardOutput=true
        })) return ReadOutput(p);
    }
    static string Quote(string s) { return "\""+s+"\""; }
    static byte[] Resource(string n) {
        using(var input=Assembly.GetExecutingAssembly().GetManifestResourceStream(n))
        using(var output=new MemoryStream()) {
            if(input==null) throw new Exception("Missing embedded file: "+n);
            input.CopyTo(output); return output.ToArray();
        }
    }
    static string Hash(byte[] bytes) {
        using(var sha=SHA256.Create()) return BitConverter.ToString(sha.ComputeHash(bytes)).Replace("-","");
    }
    static bool Trusted(string store,string thumb) {
        using(var s=new X509Store(store,StoreLocation.LocalMachine)) {
            s.Open(OpenFlags.ReadOnly);
            return s.Certificates.Find(X509FindType.FindByThumbprint,thumb,false).Count!=0;
        }
    }
    static void RemoveTrust(string thumb) {
        if(!Regex.IsMatch(thumb??"","^[A-Fa-f0-9]{40}$")) return;
        foreach(string store in new[]{"TrustedPublisher","Root"}) if(Trusted(store,thumb))
            Run("certutil.exe","-delstore "+store+" "+thumb);
    }
    static void CheckDirectory(string path) {
        if(Directory.Exists(path) && (File.GetAttributes(path)&FileAttributes.ReparsePoint)!=0)
            throw new Exception("Unsafe installation directory.");
    }
    static string[] Packages() {
        string output=Run("pnputil.exe","/enum-drivers");
        return Regex.Split(output,@"\r?\n\s*\r?\n").Where(b=>Regex.IsMatch(b,@"(?im):\s*PortallVirtualDisplay\.inf\s*$"))
            .Select(b=>Regex.Match(b,@"(?im):\s*(oem[0-9]+\.inf)\s*$").Groups[1].Value)
            .Where(s=>s.Length>0).Distinct(StringComparer.OrdinalIgnoreCase).ToArray();
    }
    static string Shortcut {get {return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.CommonDesktopDirectory),"Portall Display.lnk");}}
    static void CreateShortcut() {
        // Windows Script Host COM creates the shortcut without a shell or script process.
        Type type=Type.GetTypeFromProgID("WScript.Shell",true);
        object shell=Activator.CreateInstance(type);
        object link=type.InvokeMember("CreateShortcut",BindingFlags.InvokeMethod,null,shell,new object[]{Shortcut});
        Type lt=link.GetType();
        lt.InvokeMember("TargetPath",BindingFlags.SetProperty,null,link,new object[]{Path.Combine(Target,"PortallDisplay.exe")});
        lt.InvokeMember("WorkingDirectory",BindingFlags.SetProperty,null,link,new object[]{Target});
        lt.InvokeMember("Description",BindingFlags.SetProperty,null,link,new object[]{"Portall - ecran independant"});
        lt.InvokeMember("Save",BindingFlags.InvokeMethod,null,link,null);
    }
    static X509Certificate2 ValidatePayload() {
        foreach(string n in Names) {
            string expected=System.Text.Encoding.ASCII.GetString(Resource(n+".sha256")).Trim();
            if(Hash(Resource(n))!=expected) throw new Exception("Embedded file hash mismatch: "+n);
        }
        var c=new X509Certificate2(Resource("PortallDevelopment.cer"));
        if(!c.Subject.StartsWith("CN=Portall Development CI ",StringComparison.Ordinal) || c.HasPrivateKey ||
            DateTime.Now<c.NotBefore || DateTime.Now>=c.NotAfter) throw new Exception("Invalid development certificate.");
        var eku=c.Extensions.OfType<X509EnhancedKeyUsageExtension>().ToArray();
        if(eku.Length!=1 || eku[0].EnhancedKeyUsages.Count!=1 || eku[0].EnhancedKeyUsages[0].Value!="1.3.6.1.5.5.7.3.3")
            throw new Exception("Certificate is not restricted to code signing.");
        var cms=new SignedCms(); cms.Decode(Resource("PortallVirtualDisplay.cat")); cms.CheckSignature(true);
        if(cms.SignerInfos.Count!=1 || cms.SignerInfos[0].Certificate.Thumbprint!=c.Thumbprint)
            throw new Exception("Catalog signature mismatch.");
        return c;
    }
    [STAThread] static int Main(string[] args) {
        Application.EnableVisualStyles();
        try {
            if(args.Length==1 && args[0]=="--self-test") { using(var cert=ValidatePayload()){} return 0; }
            if(!new WindowsPrincipal(WindowsIdentity.GetCurrent()).IsInRole(WindowsBuiltInRole.Administrator))
                throw new Exception("Administrator permission required.");
            if(!Environment.Is64BitOperatingSystem || Environment.OSVersion.Version.Build<22000 ||
               Environment.GetEnvironmentVariable("PROCESSOR_ARCHITECTURE")!="AMD64")
                throw new Exception("Windows 11 x64 required.");
            CheckDirectory(Target);
            if(args.Length==1 && args[0]=="--uninstall") {
                if(MessageBox.Show("Retirer le pilote Portall et son certificat de test ?","Portall",MessageBoxButtons.YesNo,MessageBoxIcon.Question)!=DialogResult.Yes) return 0;
                if(Process.GetProcessesByName("PortallMonitor").Length>0 || Process.GetProcessesByName("PortallDisplay").Length>0)
                    throw new Exception("Fermez Portall Display avant la desinstallation.");
                foreach(string p in Packages()) Run("pnputil.exe","/delete-driver "+p+" /uninstall");
                if(Packages().Length!=0) throw new Exception("Des pilotes Portall restent presents.");
                string state=Path.Combine(Target,"certificate.txt");
                if(File.Exists(state)) RemoveTrust(File.ReadAllText(state).Trim());
                if(File.Exists(Shortcut)) File.Delete(Shortcut);
                Registry.LocalMachine.DeleteSubKeyTree(@"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\PortallDisplay",false);
                // The running setup executable cannot be deleted here.
                foreach(string n in Names.Concat(new[]{"certificate.txt"})) {string p=Path.Combine(Target,n); if(File.Exists(p)) File.Delete(p);}
                MessageBox.Show("Pilote et certificat retires. Le fichier PortallSetup.exe reste dans le dossier Portall.","Portall"); return 0;
            }
            if(args.Length!=0) throw new Exception("Unknown argument.");
            using(var cert=ValidatePayload()) {
                string message="Portall Display - version de developpement\r\n\r\n"+
                    "Installer ou mettre a jour le pilote Windows et creer le raccourci Portall Display ?\r\n\r\n"+
                    "TEST uniquement sur un PC/VM dedie. Le certificat auto-signe sera ajoute aux magasins de confiance de Windows (Root et TrustedPublisher). "+
                    "Ce n'est pas une certification Microsoft. Aucun parametre Secure Boot ou de verification des signatures ne sera modifie.\r\n\r\n"+
                    cert.Subject+"\r\nSHA256 : "+Hash(cert.RawData)+"\r\nExpiration : "+cert.NotAfter.ToString("g");
                if(MessageBox.Show(message,"Portall Setup",MessageBoxButtons.YesNo,MessageBoxIcon.Warning,MessageBoxDefaultButton.Button2)!=DialogResult.Yes) return 0;
                if(Process.GetProcessesByName("PortallMonitor").Length>0 || Process.GetProcessesByName("PortallDisplay").Length>0)
                    throw new Exception("Fermez Portall Display et l'ancien assistant avant la mise a jour.");
                Directory.CreateDirectory(Target); CheckDirectory(Target);
                // Unique directory under administrator-controlled Program Files.
                string stage=Path.Combine(Target,"stage-"+Guid.NewGuid().ToString("N"));
                Directory.CreateDirectory(stage);
                bool rootAdded=false,publisherAdded=false,staged=false;
                try {
                    foreach(string n in Names) File.WriteAllBytes(Path.Combine(stage,n),Resource(n));
                    string cer=Path.Combine(stage,"PortallDevelopment.cer");
                    if(!Trusted("Root",cert.Thumbprint)){ Run("certutil.exe","-addstore Root "+Quote(cer)); rootAdded=true; }
                    if(!Trusted("TrustedPublisher",cert.Thumbprint)){ Run("certutil.exe","-addstore TrustedPublisher "+Quote(cer)); publisherAdded=true; }
                    // PnPUtil checks the catalog and its INF/DLL hashes using Windows trust.
                    string[] old=Packages();
                    string result=Run("pnputil.exe","/add-driver "+Quote(Path.Combine(stage,"PortallVirtualDisplay.inf"))+" /install");
                    staged=true;
                    string[] now=Packages();
                    string[] fresh=now.Except(old,StringComparer.OrdinalIgnoreCase).ToArray();
                    string installed=fresh.Length==1?fresh[0]:null;
                    if(installed==null && now.Length==1) installed=now[0];
                    if(installed==null) throw new Exception("Cannot identify the new Portall package safely.\r\n"+result);
                    // Never force removal and never target a non-Portall INF.
                    foreach(string p in old) if(!p.Equals(installed,StringComparison.OrdinalIgnoreCase))
                        Run("pnputil.exe","/delete-driver "+p+" /uninstall");
                    string previous=Path.Combine(Target,"certificate.txt");
                    var oldThumbs=new List<string>();
                    if(File.Exists(previous)) oldThumbs.Add(File.ReadAllText(previous).Trim());
                    // Exact previously issued Portall test certificate from the first manual installation.
                    oldThumbs.Add("6AD629E182EB7F4048AFE1B8BBA36D360403789D");
                    if(Packages().Length==1) foreach(string thumb in oldThumbs.Distinct(StringComparer.OrdinalIgnoreCase))
                        if(!thumb.Equals(cert.Thumbprint,StringComparison.OrdinalIgnoreCase)) RemoveTrust(thumb);
                    foreach(string n in Names) File.Copy(Path.Combine(stage,n),Path.Combine(Target,n),true);
                    File.WriteAllText(previous,cert.Thumbprint);
                    string setupPath=Path.Combine(Target,"PortallSetup.exe");
                    if(!String.Equals(Assembly.GetExecutingAssembly().Location,setupPath,StringComparison.OrdinalIgnoreCase))
                        File.Copy(Assembly.GetExecutingAssembly().Location,setupPath,true);
                    CreateShortcut();
                    using(var key=Registry.LocalMachine.CreateSubKey(@"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\PortallDisplay")) {
                        key.SetValue("DisplayName","Portall Display (test)");
                        key.SetValue("Publisher","Portall");
                        key.SetValue("UninstallString",Quote(setupPath)+" --uninstall");
                        key.SetValue("NoModify",1);key.SetValue("NoRepair",1);
                    }
                    MessageBox.Show("Installation terminee. Ouvrez Portall Display depuis le bureau (sans administrateur).\r\n\r\nLe pilote a ete accepte. La creation du moniteur reste a verifier. Redemarrez si Windows le demande.","Portall",MessageBoxButtons.OK,MessageBoxIcon.Information);
                } catch {
                    if(!staged) {
                        if(publisherAdded) Run("certutil.exe","-delstore TrustedPublisher "+cert.Thumbprint);
                        if(rootAdded) Run("certutil.exe","-delstore Root "+cert.Thumbprint);
                    }
                    throw;
                } finally {Directory.Delete(stage,true);}
            }
            return 0;
        } catch(Exception e) { MessageBox.Show(e.Message,"Portall - installation interrompue",MessageBoxButtons.OK,MessageBoxIcon.Error); return 1; }
    }
}
