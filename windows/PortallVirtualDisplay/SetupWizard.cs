using System;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Windows.Forms;
using System.Threading.Tasks;
using System.Reflection;

// Original vector illustration rendered at the native display resolution.
// No remote images, downloaded executables or external UI dependencies.
[assembly: AssemblyTitle("Portall Setup")]
[assembly: AssemblyDescription("Portall Display installation assistant - development edition")]
[assembly: AssemblyCompany("Portall")]
[assembly: AssemblyProduct("Portall Display")]
[assembly: AssemblyFileVersion("0.1.0.0")]
[assembly: AssemblyVersion("0.1.0.0")]

internal sealed class SetupWizard : Form {
    static readonly Color Ink=Color.FromArgb(21,32,55), Muted=Color.FromArgb(85,101,125), Accent=Color.FromArgb(54,85,220);
    readonly Action<Action<int,string>> install;
    readonly string subject,hash;
    readonly DateTime expiry;
    readonly bool upgrade;
    readonly Panel content=new Panel {Dock=DockStyle.Fill,BackColor=Color.White};
    readonly Label eyebrow=new Label {AutoSize=true,ForeColor=Accent,Font=new Font("Segoe UI",10,FontStyle.Bold)};
    readonly Label heading=new Label {AutoSize=false,ForeColor=Ink,Font=new Font("Segoe UI",24,FontStyle.Bold)};
    readonly Label description=new Label {AutoSize=false,ForeColor=Muted,Font=new Font("Segoe UI",11)};
    readonly Panel detail=new Panel {BackColor=Color.FromArgb(244,247,252)};
    readonly Label detailText=new Label {AutoSize=false,ForeColor=Ink,Font=new Font("Segoe UI",10)};
    readonly TextBox certificate=new TextBox {Multiline=true,ReadOnly=true,BorderStyle=BorderStyle.None,BackColor=Color.FromArgb(244,247,252),ForeColor=Muted,Font=new Font("Consolas",9),ScrollBars=ScrollBars.Vertical};
    readonly CheckBox consent=new CheckBox {AutoSize=false,ForeColor=Ink,Font=new Font("Segoe UI",10)};
    readonly ProgressBar progress=new ProgressBar {Minimum=0,Maximum=100,Visible=false};
    readonly Button next=new Button {Text="Continuer",FlatStyle=FlatStyle.Flat,BackColor=Accent,ForeColor=Color.White,Font=new Font("Segoe UI",11,FontStyle.Bold),Cursor=Cursors.Hand};
    readonly Button back=new Button {Text="Annuler",FlatStyle=FlatStyle.Flat,BackColor=Color.White,ForeColor=Ink,Font=new Font("Segoe UI",10),Cursor=Cursors.Hand};
    readonly Label footer=new Label {Text="Portall  •  Windows 11 x64",AutoSize=true,Font=new Font("Segoe UI",9),ForeColor=Muted};
    int page=0;
    bool running=false;
    public int ExitCode {get;private set;}
    public SetupWizard(string certSubject,string certHash,DateTime certExpiry,bool isUpgrade,Action<Action<int,string>> installAction) {
        subject=certSubject;hash=certHash;expiry=certExpiry;upgrade=isUpgrade;install=installAction;
        Text="Portall Display — Installation";StartPosition=FormStartPosition.CenterScreen;
        AutoScaleMode=AutoScaleMode.Dpi;ClientSize=new Size(880,560);MinimumSize=new Size(820,570);
        FormBorderStyle=FormBorderStyle.FixedDialog;MaximizeBox=false;MinimizeBox=false;BackColor=Color.White;
        Font=new Font("Segoe UI",10);
        var art=new Hero {Dock=DockStyle.Left,Width=318};
        Controls.Add(content);Controls.Add(art);
        content.Controls.Add(eyebrow);content.Controls.Add(heading);content.Controls.Add(description);content.Controls.Add(detail);
        detail.Controls.Add(detailText);detail.Controls.Add(certificate);
        content.Controls.Add(consent);content.Controls.Add(progress);content.Controls.Add(next);content.Controls.Add(back);content.Controls.Add(footer);
        next.FlatAppearance.BorderSize=0;back.FlatAppearance.BorderColor=Color.FromArgb(214,221,233);
        next.Click+=async(s,e)=>await Advance();
        back.Click+=(s,e)=>{if(page==1){ShowPage(0);}else Close();};
        consent.CheckedChanged+=(s,e)=>{if(page==1)next.Enabled=consent.Checked;};
        FormClosing+=(s,e)=>{if(running)e.Cancel=true;};
        content.Resize+=(s,e)=>LayoutPage();
        ShowPage(0);
    }
    void LayoutPage(){
        int w=content.ClientSize.Width-64, h=content.ClientSize.Height;
        eyebrow.Location=new Point(32,34);
        heading.SetBounds(30,67,w,88);
        description.SetBounds(32,160,w,76);
        detail.SetBounds(32,242,w,155);
        detailText.SetBounds(16,12,w-32,70);
        certificate.SetBounds(16,82,w-32,62);
        consent.SetBounds(32,404,w,54);
        progress.SetBounds(32,410,w,14);
        next.SetBounds(content.ClientSize.Width-164,h-69,132,42);
        back.SetBounds(content.ClientSize.Width-304,h-69,126,42);
        footer.Location=new Point(32,h-55);
    }
    void ShowPage(int p){
        page=p;
        consent.Visible=p==1;certificate.Visible=p==1;progress.Visible=p==2;
        detail.Visible=p!=2;
        back.Visible=p!=2&&p!=3&&p!=4;
        next.Visible=p!=2;next.Enabled=true;
        switch(p){
            case 0:
                eyebrow.Text="01 / 03   BIENVENUE";
                heading.Text=upgrade?"Mettre à jour Portall":"Un écran de plus.\r\nSans câble.";
                description.Text="Transformez votre écran ESP32-P4 en véritable extension du bureau Windows.";
                detailText.Text="Bureau étendu indépendant\r\nConnexion locale sécurisée\r\nInstallation et raccourci automatiques";
                next.Text="Continuer";back.Text="Annuler";break;
            case 1:
                eyebrow.Text="02 / 03   AUTORISATION";
                heading.Text="Certificat\r\nde développement";
                description.Text="Version expérimentale réservée à un PC ou une VM de test. L'éditeur n'est pas certifié par Microsoft.";
                detailText.Text="Le certificat autosigné sera ajouté à Root et TrustedPublisher pour toute la machine. Secure Boot et les protections Windows restent inchangés.";
                certificate.Text=subject+"\r\nSHA256 : "+hash+"\r\nExpiration : "+expiry.ToString("g");
                consent.Text="J'accepte explicitement cette confiance système pour ce certificat de test.";
                consent.Checked=false;next.Enabled=false;next.Text="Installer";back.Text="Retour";break;
            case 2:
                eyebrow.Text="03 / 03   INSTALLATION";
                heading.Text="Installation\r\nen cours";
                description.Text="Préparation des fichiers…";
                progress.Value=0;break;
            case 3:
                eyebrow.Text="INSTALLATION TERMINÉE";
                heading.Text="Bienvenue\r\nsur Portall.";
                description.Text="Ouvrez Portall Display depuis votre bureau Windows, en tant qu'utilisateur normal.";
                detailText.Text="Pilote accepté par Windows.\r\nRaccourci créé sur le bureau.\r\nRedémarrez si Windows le demande.";
                next.Text="Terminer";break;
            case 4:
                eyebrow.Text="INSTALLATION INTERROMPUE";
                heading.Text="Une étape\r\na échoué";
                description.Text="Consultez le message ci-dessous. Ne désactivez aucune protection Windows.";
                detailText.Text="";certificate.Visible=true;certificate.SetBounds(12,12,detail.Width-24,detail.Height-24);
                next.Text="Fermer";break;
        }
        LayoutPage();
        if(p==4)certificate.SetBounds(12,12,detail.Width-24,detail.Height-24);
    }
    async Task Advance(){
        if(page==0){ShowPage(1);return;}
        if(page==3||page==4){Close();return;}
        if(page!=1||!consent.Checked||running)return;
        running=true;ShowPage(2);
        // Progress<T> marshals reports back to the WinForms UI thread.
        var updates=new Progress<Tuple<int,string>>(v=>{progress.Value=v.Item1;description.Text=v.Item2;});
        try {
            await Task.Run(()=>install((value,message)=>((IProgress<Tuple<int,string>>)updates).Report(Tuple.Create(value,message))));
            ExitCode=0;ShowPage(3);
        }catch(Exception e){
            ExitCode=1;ShowPage(4);certificate.Text=e.Message;
        }finally{running=false;}
    }
    internal sealed class Hero : Panel {
        public Hero(){DoubleBuffered=true;ResizeRedraw=true;}
        static GraphicsPath Round(RectangleF r,float radius) {
            var p=new GraphicsPath();float d=radius*2;
            p.AddArc(r.X,r.Y,d,d,180,90);p.AddArc(r.Right-d,r.Y,d,d,270,90);
            p.AddArc(r.Right-d,r.Bottom-d,d,d,0,90);p.AddArc(r.X,r.Bottom-d,d,d,90,90);p.CloseFigure();return p;
        }
        static void Fill(Graphics g,Brush b,float x,float y,float w,float h,float r){using(var p=Round(new RectangleF(x,y,w,h),r))g.FillPath(b,p);}
        static void Device(Graphics g,float x,float y,float w,float h,bool tablet){
            using(var shadow=new SolidBrush(Color.FromArgb(48,0,0,0)))Fill(g,shadow,x+5,y+9,w,h,12);
            using(var frame=new SolidBrush(Color.FromArgb(20,30,61)))Fill(g,frame,x,y,w,h,12);
            using(var screen=new LinearGradientBrush(new RectangleF(x+7,y+7,w-14,h-14),Color.FromArgb(72,101,240),Color.FromArgb(61,205,216),35f))
                Fill(g,screen,x+7,y+7,w-14,h-14,6);
            using(var glass=new SolidBrush(Color.FromArgb(125,245,249,255))){
                Fill(g,glass,x+18,y+20,w*.46f,8,4);
                Fill(g,glass,x+18,y+35,w*.32f,5,2);
                for(int i=0;i<3;i++)Fill(g,glass,x+18+i*(w-43)/3,y+h*.53f,(w-54)/3,h*.24f,5);
            }
            if(!tablet)using(var metal=new SolidBrush(Color.FromArgb(180,199,230))){Fill(g,metal,x+w*.44f,y+h,w*.12f,15,2);Fill(g,metal,x+w*.28f,y+h+14,w*.44f,6,3);}
        }
        protected override void OnPaint(PaintEventArgs e){
            base.OnPaint(e);var g=e.Graphics;g.SmoothingMode=SmoothingMode.AntiAlias;g.TextRenderingHint=System.Drawing.Text.TextRenderingHint.AntiAliasGridFit;
            if(Width<1||Height<1)return;
            using(var bg=new LinearGradientBrush(ClientRectangle,Color.FromArgb(16,27,73),Color.FromArgb(65,49,164),55f))g.FillRectangle(bg,ClientRectangle);
            g.ScaleTransform(Width/318f,Height/560f);
            using(var glow=new SolidBrush(Color.FromArgb(27,119,197,255)))g.FillEllipse(glow,-110,90,460,340);
            using(var ring=new Pen(Color.FromArgb(45,180,206,255),1.2f)){
                g.DrawEllipse(ring,-46,112,408,280);g.DrawEllipse(ring,-24,133,364,238);
            }
            using(var white=new SolidBrush(Color.White))
            using(var pale=new SolidBrush(Color.FromArgb(202,214,255)))
            using(var title=new Font("Segoe UI",22,FontStyle.Bold,GraphicsUnit.Pixel))
            using(var sub=new Font("Segoe UI",13,FontStyle.Regular,GraphicsUnit.Pixel))
            using(var headline=new Font("Segoe UI",25,FontStyle.Bold,GraphicsUnit.Pixel)){
                g.DrawString("PORTALL",title,white,27,35);
                g.DrawString("D I S P L A Y",sub,pale,30,67);
                Device(g,27,164,188,119,false);
                Device(g,145,250,146,101,true);
                using(var signal=new Pen(Color.FromArgb(162,226,255),3f)){
                    signal.StartCap=LineCap.Round;signal.EndCap=LineCap.Round;
                    g.DrawArc(signal,209,182,51,42,225,90);
                    g.DrawArc(signal,220,195,29,25,225,90);
                    g.DrawArc(signal,231,207,8,8,225,90);
                }
                g.DrawString("Votre espace.\r\nPlus grand.",headline,white,28,400);
                g.DrawString("Un deuxième écran,\r\nune nouvelle liberté.",sub,pale,30,474);
            }
        }
    }
}
