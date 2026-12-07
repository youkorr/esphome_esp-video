// SPDX-License-Identifier: MIT
// Copyright (c) 2024-2026 youkorr
// Part of Portall: https://github.com/youkorr/esphome_esp-video
//
// Portall Widgets on Windows: the board on the Portall screen, the editor on
// the main one, and what feeds them both.
//
// The pages (widgets/*.html) are drawn by WebView2, the Edge runtime Windows
// 11 carries and updates itself. They hold no secret and fetch nothing: this
// file hands them the PC's state from PortallMonitor.exe, and the answers of
// the household's servers, which it asks itself with keys kept encrypted by
// Windows (DPAPI) and never shown to a page again.
//
// The board is a borderless window covering the Portall screen. As a
// "wallpaper" it stays below every other window, the way Wallpaper Engine's
// does, so a window dragged onto that screen goes over it; "top" keeps it
// above everything. It never takes the focus from what is being typed in.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Globalization;
using System.IO;
using System.Net;
using System.Net.Security;
using System.Net.Sockets;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Security.Cryptography.X509Certificates;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

internal static class WidgetFiles {
    internal const string AppHost = "portall.example";
    internal const string FilesHost = "files.portall.example";
    internal static string DataDir { get { return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData), "Portall", "Widgets"); } }
    internal static string CacheDir { get { return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Portall", "Widgets"); } }
    internal static string FilesDir { get { return Path.Combine(DataDir, "files"); } }
    internal static string LayoutPath { get { return Path.Combine(DataDir, "layout.json"); } }
    internal static string ServersPath { get { return Path.Combine(DataDir, "servers.json"); } }
    internal const int MaxLayout = 2 * 1024 * 1024;
    internal static readonly string[] Pages = {"board.html","board.js","editor.html","editor.js","widgets.css","widgets.js"};

    internal static JavaScriptSerializer Json() { return new JavaScriptSerializer { MaxJsonLength = 8 * 1024 * 1024 }; }
    internal static string Text(object value) { return Json().Serialize(value); }

    // The pages travel inside PortallDisplay.exe and are written out where
    // WebView2 can serve them, again whenever they differ from what is there.
    internal static string ExtractWeb() {
        string dir = Path.Combine(CacheDir, "web");
        Directory.CreateDirectory(dir);
        foreach (string name in Pages) {
            byte[] data = Resource("widgets/" + name);
            if (data == null) throw new IOException("Page des widgets absente : " + name);
            string path = Path.Combine(dir, name);
            if (File.Exists(path) && Same(File.ReadAllBytes(path), data)) continue;
            File.WriteAllBytes(path, data);
        }
        return dir;
    }
    internal static byte[] Resource(string name) {
        using (var input = Assembly.GetExecutingAssembly().GetManifestResourceStream(name)) {
            if (input == null) return null;
            using (var output = new MemoryStream()) { input.CopyTo(output); return output.ToArray(); }
        }
    }
    static bool Same(byte[] a, byte[] b) {
        if (a.Length != b.Length) return false;
        for (int i = 0; i < a.Length; i++) if (a[i] != b[i]) return false;
        return true;
    }

    // The layout as the editor saved it, or null: missing, unreadable and not
    // an object all mean the same thing, which is "the editor never saved".
    internal static string LoadLayout() {
        try {
            if (!File.Exists(LayoutPath)) return null;
            string text = File.ReadAllText(LayoutPath, Encoding.UTF8);
            if (text.Length > MaxLayout) return null;
            return Json().DeserializeObject(text) is Dictionary<string, object> ? text : null;
        } catch (Exception) { return null; }
    }
    internal static void WriteAtomic(string path, string text) {
        Directory.CreateDirectory(Path.GetDirectoryName(path));
        string temp = path + ".tmp";
        File.WriteAllText(temp, text, new UTF8Encoding(false));
        if (File.Exists(path)) File.Replace(temp, path, null);
        else File.Move(temp, path);
    }
    internal static string ModeOf(string layout) {
        try {
            var root = Json().DeserializeObject(layout) as Dictionary<string, object>;
            object display, mode;
            if (root != null && root.TryGetValue("display", out display) && display is Dictionary<string, object> &&
                ((Dictionary<string, object>)display).TryGetValue("mode", out mode) && mode is string) {
                string m = (string)mode;
                if (m == "wallpaper" || m == "top" || m == "off") return m;
            }
        } catch (Exception) {}
        return "wallpaper";
    }

    // A picture the household chose, copied where the pages may show it, under
    // a name made from its content so the same picture is kept once.
    internal static readonly string[] PictureTypes = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"};
    internal const int MaxPicture = 50 * 1024 * 1024;
    internal static string CopyPicture(string source) {
        string ext = Path.GetExtension(source).ToLowerInvariant();
        if (Array.IndexOf(PictureTypes, ext) < 0) throw new IOException("Ce fichier n'est pas une image.");
        if (new FileInfo(source).Length > MaxPicture) throw new IOException("Image trop lourde : 50 Mo au plus.");
        return SavePicture(File.ReadAllBytes(source));
    }
    // What a picture is, from its first bytes rather than from a name or a
    // server's word for it; null for anything that is not one.
    internal static string PictureKind(byte[] data) {
        if (data == null || data.Length < 12) return null;
        if (data[0] == 0x89 && data[1] == 'P' && data[2] == 'N' && data[3] == 'G') return ".png";
        if (data[0] == 0xFF && data[1] == 0xD8 && data[2] == 0xFF) return ".jpg";
        if (data[0] == 'G' && data[1] == 'I' && data[2] == 'F' && data[3] == '8') return ".gif";
        if (data[0] == 'R' && data[1] == 'I' && data[2] == 'F' && data[3] == 'F' && data[8] == 'W' && data[9] == 'E' && data[10] == 'B' && data[11] == 'P') return ".webp";
        if (data[0] == 'B' && data[1] == 'M') return ".bmp";
        return null;
    }
    internal static string SavePicture(byte[] data) {
        string ext = PictureKind(data);
        if (ext == null) throw new IOException("Ce fichier n'est pas une image.");
        if (data.Length > MaxPicture) throw new IOException("Image trop lourde : 50 Mo au plus.");
        Directory.CreateDirectory(FilesDir);
        string hash;
        using (var sha = SHA256.Create()) hash = BitConverter.ToString(sha.ComputeHash(data)).Replace("-", "").Substring(0, 20).ToLowerInvariant();
        string name = hash + ext;
        string target = Path.Combine(FilesDir, name);
        if (!File.Exists(target)) {
            File.WriteAllBytes(target + ".tmp", data);
            File.Move(target + ".tmp", target);
        }
        return "https://" + FilesHost + "/" + name;
    }

    // A wallpaper from a link: fetched once, kept on this PC, so the board
    // neither depends on the site later nor asks it for anything while shown.
    internal static string DownloadPicture(string url) {
        Uri uri;
        if (!Uri.TryCreate((url ?? "").Trim(), UriKind.Absolute, out uri) || (uri.Scheme != "http" && uri.Scheme != "https") || uri.UserInfo != "")
            throw new IOException("Une adresse qui commence par http:// ou https://, s'il vous plaît.");
        try { ServicePointManager.SecurityProtocol |= SecurityProtocolType.Tls12 | (SecurityProtocolType)12288; }
        catch (NotSupportedException) { ServicePointManager.SecurityProtocol |= SecurityProtocolType.Tls12; }
        var req = (HttpWebRequest)WebRequest.Create(uri);
        req.Timeout = 20000;
        req.ReadWriteTimeout = 20000;
        req.AllowAutoRedirect = true;
        req.MaximumAutomaticRedirections = 5;
        req.UserAgent = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Portall-Widgets";
        req.Accept = "image/avif,image/webp,image/png,image/jpeg,image/*;q=0.8";
        byte[] data;
        string type;
        try {
            using (var res = (HttpWebResponse)req.GetResponse()) {
                type = (res.ContentType ?? "").ToLowerInvariant();
                if (res.ContentLength > MaxPicture) throw new IOException("Image trop lourde : 50 Mo au plus.");
                using (var input = res.GetResponseStream()) using (var buffer = new MemoryStream()) {
                    var chunk = new byte[65536];
                    int n;
                    while ((n = input.Read(chunk, 0, chunk.Length)) > 0) {
                        buffer.Write(chunk, 0, n);
                        if (buffer.Length > MaxPicture) throw new IOException("Image trop lourde : 50 Mo au plus.");
                    }
                    data = buffer.ToArray();
                }
            }
        } catch (WebException e) {
            var res = e.Response as HttpWebResponse;
            throw new IOException(res != null ? "Le site a répondu " + (int)res.StatusCode + "." : "Le site ne répond pas (" + e.Status + ").");
        }
        if (PictureKind(data) == null)
            throw new IOException(type.StartsWith("text/html", StringComparison.Ordinal)
                ? "Ce lien mène à une page, pas à une image : ouvrez l'image elle-même puis copiez son adresse."
                : "Ce lien ne donne pas une image que Portall sait afficher (JPEG, PNG, GIF, WebP ou BMP).");
        return SavePicture(data);
    }

    internal static string Get(Dictionary<string, object> m, string key) {
        object v;
        return m != null && m.TryGetValue(key, out v) ? v as string : null;
    }
}

// ---------------------------------------------- the screens' downloads
// What was downloaded on the panels, offered as backgrounds and pictures.
// The add-on gives it only to this PC: the same pinned certificate and the
// same saved key as the picture's own connection, on port 7253.
internal static class WidgetAddon {
    internal static string Host;
    internal static int Port = 7253;   // a field only so a test can point it elsewhere
    const int Thumbs = 60;

    sealed class Session : IDisposable {
        readonly TcpClient tcp;
        readonly SslStream tls;
        internal Session(string host) {
            if (string.IsNullOrEmpty(host)) throw new IOException("L'adresse de l'add-on Portall n'est pas encore indiquée dans Portall Display.");
            byte[] saved = PortallDisplay.SavedPairing(host);
            if (saved == null) throw new IOException("Ce PC n'est pas encore appairé avec l'add-on Portall : connectez Portall Display une première fois.");
            tcp = new TcpClient();
            try {
                if (!tcp.ConnectAsync(host, Port).Wait(4000)) throw new IOException("timeout");
            } catch (Exception) {
                tcp.Close();
                throw new IOException("L'add-on ne répond pas sur le port " + Port + " : mettez-le à jour, et vérifiez que l'écran secondaire et Portall Display y sont activés.");
            }
            tcp.ReceiveTimeout = 20000;
            tcp.SendTimeout = 8000;
            tls = new SslStream(tcp.GetStream(), false, (s, cert, chain, errors) => {
                if (cert == null) return false;
                byte[] pin;
                using (var sha = SHA256.Create()) pin = sha.ComputeHash(cert.GetRawCertData());
                int diff = 0;
                for (int i = 0; i < 32; i++) diff |= pin[i] ^ saved[i];
                return diff == 0;
            });
            tls.AuthenticateAsClient("Portall Display", null, System.Security.Authentication.SslProtocols.Tls12, false);
            var hello = new byte[37];
            Encoding.ASCII.GetBytes("PF01R").CopyTo(hello, 0);
            Buffer.BlockCopy(saved, 32, hello, 5, 32);
            tls.Write(hello, 0, hello.Length);
            tls.Flush();
            if (tls.ReadByte() != 1) throw new IOException("L'add-on Portall ne reconnaît pas ce PC : refaites l'appairage dans Portall Display.");
        }
        internal byte[] Ask(char kind, string reference) {
            byte[] request;
            if (reference == null) request = new[] { (byte)kind };
            else {
                byte[] r = Encoding.UTF8.GetBytes(reference);
                if (r.Length == 0 || r.Length > 1024) return new byte[0];
                request = new byte[3 + r.Length];
                request[0] = (byte)kind; request[1] = (byte)(r.Length >> 8); request[2] = (byte)r.Length;
                Buffer.BlockCopy(r, 0, request, 3, r.Length);
            }
            tls.Write(request, 0, request.Length);
            tls.Flush();
            byte[] head = Read(4);
            long size = ((long)head[0] << 24) | ((long)head[1] << 16) | ((long)head[2] << 8) | head[3];
            if (size > WidgetFiles.MaxPicture) throw new IOException("Réponse trop grande.");
            return Read((int)size);
        }
        byte[] Read(int n) {
            var b = new byte[n];
            int p = 0;
            while (p < n) {
                int got = tls.Read(b, p, n - p);
                if (got == 0) throw new IOException("L'add-on a coupé la connexion.");
                p += got;
            }
            return b;
        }
        public void Dispose() { try { tls.Dispose(); } catch (Exception) {} tcp.Close(); }
    }

    // The pictures, newest first, each with a small JPEG of it to choose from.
    internal static List<Dictionary<string, object>> Gallery() {
        using (var session = new Session(Host)) {
            var list = WidgetFiles.Json().DeserializeObject(Encoding.UTF8.GetString(session.Ask('L', null))) as object[];
            var items = new List<Dictionary<string, object>>();
            if (list == null) return items;
            foreach (object o in list) {
                var e = o as Dictionary<string, object>;
                string reference = WidgetFiles.Get(e, "ref");
                if (reference == null) continue;
                var item = new Dictionary<string, object> { {"ref", reference}, {"name", WidgetFiles.Get(e, "name") ?? reference}, {"screen", WidgetFiles.Get(e, "screen") ?? ""} };
                if (items.Count < Thumbs) {
                    byte[] thumb = session.Ask('T', reference);
                    if (thumb.Length > 0 && WidgetFiles.PictureKind(thumb) == ".jpg") item["thumb"] = "data:image/jpeg;base64," + Convert.ToBase64String(thumb);
                }
                items.Add(item);
            }
            return items;
        }
    }
    // One of them, copied to this PC like any picture chosen here.
    internal static string Fetch(string reference) {
        using (var session = new Session(Host)) {
            byte[] data = session.Ask('G', reference);
            if (data.Length == 0) throw new IOException("Cette image n'est plus sur l'add-on.");
            return WidgetFiles.SavePicture(data);
        }
    }
}

// ------------------------------------------------------------------ servers

internal sealed class WidgetServer {
    internal string Id, Kind, Name, Url, Pin;
    internal byte[] Key;            // the key, encrypted by Windows for this user
    internal DateTime Due = DateTime.MinValue;
    internal int Busy;
    internal string Last;           // the last message sent about it

    static readonly byte[] Entropy = Encoding.UTF8.GetBytes("Portall Widgets server key");
    internal static byte[] Protect(string key) {
        return ProtectedData.Protect(Encoding.UTF8.GetBytes(key), Entropy, DataProtectionScope.CurrentUser);
    }
    internal string Secret() {
        return Encoding.UTF8.GetString(ProtectedData.Unprotect(Key, Entropy, DataProtectionScope.CurrentUser));
    }
    internal Dictionary<string, object> Public() {
        return new Dictionary<string, object> { {"id", Id}, {"kind", Kind}, {"name", Name}, {"url", Url} };
    }
    internal Dictionary<string, object> Stored() {
        return new Dictionary<string, object> { {"id", Id}, {"kind", Kind}, {"name", Name}, {"url", Url},
                                                {"key", Convert.ToBase64String(Key)}, {"pin", Pin ?? ""} };
    }
    // scheme://host[:port], nothing else: a path, a query or a user name in
    // the address would be something to get wrong later.
    internal static string CleanUrl(string text) {
        Uri uri;
        if (string.IsNullOrEmpty(text) || !Uri.TryCreate(text.Trim(), UriKind.Absolute, out uri)) return null;
        if (uri.Scheme != Uri.UriSchemeHttp && uri.Scheme != Uri.UriSchemeHttps) return null;
        if (!string.IsNullOrEmpty(uri.UserInfo) || string.IsNullOrEmpty(uri.Host)) return null;
        return uri.GetLeftPart(UriPartial.Authority);
    }
    internal static string Fingerprint(X509Certificate cert) {
        using (var sha = SHA256.Create()) return BitConverter.ToString(sha.ComputeHash(cert.GetRawCertData())).Replace("-", ":");
    }
}

// What a server answered: a body and its HTTP status, or why there was none.
internal sealed class WidgetAnswer {
    internal int Status;
    internal string Body, Error, SeenPin;
    internal bool TrustFailed;
}

internal static class WidgetFetch {
    // Each section of Unraid's GraphQL is asked on its own: a field an older
    // Unraid does not have then costs that section and not the whole widget.
    internal static readonly string[][] UnraidQueries = {
        new[] {"vars", "query{vars{name version}}"},
        new[] {"array", "query{array{state capacity{kilobytes{free used total}} parities{name temp size status} disks{name temp size fsSize fsUsed status isSpinning} caches{name temp size fsSize fsUsed status isSpinning}}}"},
        new[] {"parity", "query{array{parityCheckStatus{status date errors progress running}}}"},
        new[] {"metrics", "query{metrics{cpu{percentTotal} memory{total used percentTotal}}}"},
        new[] {"docker", "query{docker{containers{state}}}"},
        new[] {"vms", "query{vms{domains{state}}}"},
    };
    const string VmsOlder = "query{vms{domain{state}}}";
    const int Limit = 2 * 1024 * 1024;

    static WidgetFetch() {
        try { ServicePointManager.SecurityProtocol |= SecurityProtocolType.Tls12 | (SecurityProtocolType)12288; }
        catch (NotSupportedException) { ServicePointManager.SecurityProtocol |= SecurityProtocolType.Tls12; }
    }

    internal static WidgetAnswer Send(WidgetServer srv, string secret, string path, string body) {
        var answer = new WidgetAnswer();
        try {
            var req = (HttpWebRequest)WebRequest.Create(srv.Url + path);
            req.Method = body == null ? "GET" : "POST";
            req.Timeout = 8000;
            req.ReadWriteTimeout = 8000;
            req.AllowAutoRedirect = false;
            req.Proxy = null;                // these are machines on the household's own network
            req.UserAgent = "Portall-Widgets";
            req.Accept = "application/json";
            if (srv.Kind == "unraid") req.Headers["x-api-key"] = secret;
            else req.Headers["Authorization"] = "PVEAPIToken=" + secret;
            // A certificate Windows trusts is accepted as it is. One it does not
            // (a server's own, self-signed) must be the one seen when the server
            // was added: its fingerprint was kept then.
            req.ServerCertificateValidationCallback = (sender, cert, chain, errors) => {
                if (cert == null) return false;
                answer.SeenPin = WidgetServer.Fingerprint(cert);
                if (errors == SslPolicyErrors.None) return true;
                answer.TrustFailed = true;
                return !string.IsNullOrEmpty(srv.Pin) && srv.Pin == answer.SeenPin;
            };
            if (body != null) {
                byte[] bytes = Encoding.UTF8.GetBytes(body);
                req.ContentType = "application/json";
                req.ContentLength = bytes.Length;
                using (var stream = req.GetRequestStream()) stream.Write(bytes, 0, bytes.Length);
            }
            using (var res = (HttpWebResponse)req.GetResponse()) { answer.Status = (int)res.StatusCode; answer.Body = Read(res); }
        } catch (WebException e) {
            var res = e.Response as HttpWebResponse;
            if (res != null) {
                using (res) { answer.Status = (int)res.StatusCode; answer.Body = Read(res); }
            } else if (answer.TrustFailed) {
                answer.Error = string.IsNullOrEmpty(srv.Pin) ? "certificat non reconnu" : "le certificat du serveur a changé depuis son ajout";
            } else if (e.Status == WebExceptionStatus.NameResolutionFailure) {
                answer.Error = "adresse introuvable";
            } else if (e.Status == WebExceptionStatus.Timeout) {
                answer.Error = "pas de réponse";
            } else if (e.Status == WebExceptionStatus.ConnectFailure) {
                answer.Error = "connexion refusée";
            } else {
                answer.Error = e.Message;
            }
        } catch (Exception e) {
            answer.Error = e.Message;
        }
        return answer;
    }
    static string Read(HttpWebResponse res) {
        using (var stream = res.GetResponseStream())
        using (var reader = new StreamReader(stream, Encoding.UTF8)) {
            var buffer = new char[8192];
            var text = new StringBuilder();
            int n;
            while ((n = reader.Read(buffer, 0, buffer.Length)) > 0) {
                text.Append(buffer, 0, n);
                if (text.Length > Limit) throw new IOException("réponse trop longue");
            }
            return text.ToString();
        }
    }
    // The body as JSON for a page, or a short object saying why not. A page
    // is never handed text that is not JSON.
    static string AsJson(WidgetAnswer a) {
        if (a.Error != null) return WidgetFiles.Text(new Dictionary<string, object> { {"error", a.Error} });
        try {
            if (WidgetFiles.Json().DeserializeObject(a.Body) is Dictionary<string, object>) return a.Body;
        } catch (Exception) {}
        return WidgetFiles.Text(new Dictionary<string, object> { {"error", "réponse illisible (HTTP " + a.Status + ")"} });
    }
    static string Refused(WidgetAnswer a, string kind) {
        if (a.Error != null) return a.Error;
        if (a.Status == 401) return (kind == "unraid" ? "clé" : "jeton") + " refusé" + (kind == "unraid" ? "e" : "") + " (401)";
        if (a.Status == 403) return "accès refusé (403)" + (kind == "proxmox" ? " : donne au jeton le rôle PVEAuditor sur /" : "");
        if (a.Status >= 300 && a.Status < 400) return "le serveur renvoie ailleurs (HTTP " + a.Status + ") : essaie l'autre de http:// et https://";
        if (a.Status == 404) return kind == "unraid" ? "pas d'API à cette adresse : il faut Unraid 7.2 ou le plugin Unraid Connect" : "pas d'API Proxmox à cette adresse (port 8006 ?)";
        return null;
    }

    // One look at a server, as the message the pages read.
    internal static string Look(WidgetServer srv, out string problem) {
        problem = null;
        string secret = srv.Secret();
        var raw = new StringBuilder("{");
        if (srv.Kind == "unraid") {
            bool any = false;
            foreach (var q in UnraidQueries) {
                var a = Send(srv, secret, "/graphql", WidgetFiles.Text(new Dictionary<string, object> { {"query", q[1]} }));
                string refused = Refused(a, "unraid");
                if (refused != null && a.Status != 400) { problem = refused; return null; }
                string json = AsJson(a);
                if (q[0] == "vms" && json.IndexOf("\"data\"", StringComparison.Ordinal) < 0) {
                    var older = Send(srv, secret, "/graphql", WidgetFiles.Text(new Dictionary<string, object> { {"query", VmsOlder} }));
                    if (older.Error == null && older.Status == 200) json = AsJson(older);
                }
                any = any || json.IndexOf("\"data\"", StringComparison.Ordinal) >= 0;
                if (raw.Length > 1) raw.Append(',');
                raw.Append('"').Append(q[0]).Append("\":").Append(json);
            }
            if (!any) { problem = "Unraid ne répond à aucune question : il faut Unraid 7.2 ou le plugin Unraid Connect"; return null; }
        } else {
            var a = Send(srv, secret, "/api2/json/cluster/resources", null);
            string refused = Refused(a, "proxmox");
            if (refused != null) { problem = refused; return null; }
            raw.Append("\"resources\":").Append(AsJson(a));
        }
        raw.Append('}');
        return raw.ToString();
    }
}

// ---------------------------------------------------------------------- hub

internal interface IWidgetPage { void Post(string json); }

// What every open page is fed: the PC's lines from PortallMonitor.exe and the
// servers' answers. It runs the helper and asks the servers only while some
// page wants them, and a page that joins late is brought up to date at once.
internal sealed class WidgetHub {
    internal static readonly WidgetHub Instance = new WidgetHub();
    readonly object guard = new object();
    readonly List<IWidgetPage> pages = new List<IWidgetPage>();
    readonly List<WidgetServer> servers = new List<WidgetServer>();
    Process helper;
    StreamWriter helperInput;
    string lastScan, lastStatus, lastCover;
    System.Threading.Timer poller, restart;
    bool loaded;

    internal void Attach(IWidgetPage page) {
        string[] replay;
        lock (guard) {
            Load();
            if (!pages.Contains(page)) pages.Add(page);
            if (helper == null) StartHelper();
            if (poller == null) poller = new System.Threading.Timer(_ => Poll(), null, 0, 1000);
            var list = new List<string> { ServersMessage() };
            foreach (var x in new[] {lastScan, lastCover, lastStatus}) if (x != null) list.Add(x);
            foreach (var s in servers) if (s.Last != null) list.Add(s.Last);
            replay = list.ToArray();
        }
        foreach (string line in replay) page.Post(line);
    }
    internal void Detach(IWidgetPage page) {
        lock (guard) {
            pages.Remove(page);
            if (pages.Count > 0) return;
            if (poller != null) { poller.Dispose(); poller = null; }
            if (restart != null) { restart.Dispose(); restart = null; }
            StopHelper();
        }
    }
    void Broadcast(string json) {
        IWidgetPage[] list;
        lock (guard) list = pages.ToArray();
        foreach (var p in list) p.Post(json);
    }

    // ------------------------------------------------------------ the PC

    void StartHelper() {
        string path = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "PortallMonitor.exe");
        if (!File.Exists(path)) return;
        int self;
        using (var me = Process.GetCurrentProcess()) self = me.Id;
        var p = new Process {
            StartInfo = new ProcessStartInfo(path, "--pc-status " + self) {
                UseShellExecute = false, CreateNoWindow = true, RedirectStandardInput = true,
                RedirectStandardOutput = true, RedirectStandardError = true, StandardOutputEncoding = new UTF8Encoding(false)
            },
            EnableRaisingEvents = true
        };
        p.OutputDataReceived += (s, e) => { if (e.Data != null) FromHelper(p, e.Data); };
        p.ErrorDataReceived += (s, e) => {};
        p.Exited += (s, e) => {
            lock (guard) {
                if (helper != p) return;
                helper = null;
                helperInput = null;
                // A helper that ended while pages still want it is started
                // again, after a pause so a crash cannot loop.
                if (pages.Count > 0 && restart == null)
                    restart = new System.Threading.Timer(_ => { lock (guard) { restart = null; if (pages.Count > 0 && helper == null) StartHelper(); } }, null, 5000, Timeout.Infinite);
            }
        };
        try {
            p.Start();
            p.BeginOutputReadLine();
            p.BeginErrorReadLine();
            helper = p;
            helperInput = p.StandardInput;
            helperInput.AutoFlush = true;
        } catch (Exception) { p.Dispose(); }
    }
    void StopHelper() {
        var p = helper;
        helper = null;
        helperInput = null;
        if (p == null) return;
        try { if (!p.HasExited) p.Kill(); } catch (InvalidOperationException) {} catch (System.ComponentModel.Win32Exception) {}
        p.Dispose();
    }
    void FromHelper(Process p, string line) {
        lock (guard) {
            if (helper != p) return;
            if (line.StartsWith("{\"t\":\"status\"", StringComparison.Ordinal)) lastStatus = line;
            else if (line.StartsWith("{\"t\":\"scan\"", StringComparison.Ordinal)) lastScan = line;
            else if (line.StartsWith("{\"t\":\"cover\"", StringComparison.Ordinal)) lastCover = line;
            else return;
        }
        Broadcast(line);
    }
    // A widget's button: only the helper's own vocabulary is passed on.
    internal void Command(string line) {
        if (!PortallDisplay.PcCommandAllowed(line)) return;
        lock (guard) {
            if (helperInput == null) return;
            try { helperInput.WriteLine(line); } catch (IOException) {} catch (ObjectDisposedException) {}
        }
    }

    // ---------------------------------------------------------- servers

    void Load() {
        if (loaded) return;
        loaded = true;
        try {
            if (!File.Exists(WidgetFiles.ServersPath)) return;
            var list = WidgetFiles.Json().DeserializeObject(File.ReadAllText(WidgetFiles.ServersPath, Encoding.UTF8)) as object[];
            if (list == null) return;
            foreach (var item in list) {
                var d = item as Dictionary<string, object>;
                string id = WidgetFiles.Get(d, "id"), kind = WidgetFiles.Get(d, "kind"), url = WidgetServer.CleanUrl(WidgetFiles.Get(d, "url"));
                string key = WidgetFiles.Get(d, "key");
                if (id == null || (kind != "unraid" && kind != "proxmox") || url == null || string.IsNullOrEmpty(key)) continue;
                servers.Add(new WidgetServer { Id = id, Kind = kind, Url = url, Name = WidgetFiles.Get(d, "name") ?? url,
                                               Pin = WidgetFiles.Get(d, "pin"), Key = Convert.FromBase64String(key) });
            }
        } catch (Exception) {}
    }
    void SaveLocked() {
        var list = new List<object>();
        foreach (var s in servers) list.Add(s.Stored());
        WidgetFiles.WriteAtomic(WidgetFiles.ServersPath, WidgetFiles.Text(list));
    }
    string ServersMessage() {
        var list = new List<object>();
        foreach (var s in servers) list.Add(s.Public());
        return WidgetFiles.Text(new Dictionary<string, object> { {"t", "servers"}, {"list", list} });
    }
    // Every second: start a look at each server that is due and not already
    // being looked at. A slow server delays only itself.
    void Poll() {
        WidgetServer[] due;
        lock (guard) {
            var list = new List<WidgetServer>();
            foreach (var s in servers) if (s.Busy == 0 && DateTime.UtcNow >= s.Due) { s.Busy = 1; list.Add(s); }
            due = list.ToArray();
        }
        foreach (var srv in due) {
            var s = srv;
            ThreadPool.QueueUserWorkItem(_ => {
                string message;
                try {
                    string problem;
                    string raw = WidgetFetch.Look(s, out problem);
                    var m = new Dictionary<string, object> { {"t", "server"}, {"id", s.Id}, {"kind", s.Kind}, {"name", s.Name},
                                                             {"ok", raw != null}, {"at", (DateTime.UtcNow - new DateTime(1970, 1, 1)).TotalMilliseconds} };
                    if (raw == null) m["error"] = problem;
                    message = WidgetFiles.Text(m);
                    // The answer is spliced in as it came: it was checked to be JSON.
                    if (raw != null) message = message.Substring(0, message.Length - 1) + ",\"raw\":" + raw + "}";
                } catch (Exception e) {
                    message = WidgetFiles.Text(new Dictionary<string, object> { {"t", "server"}, {"id", s.Id}, {"kind", s.Kind}, {"name", s.Name}, {"ok", false}, {"error", e.Message} });
                }
                bool still;
                lock (guard) {
                    still = servers.Contains(s);
                    s.Last = still ? message : null;
                    s.Due = DateTime.UtcNow.AddSeconds(10);
                    s.Busy = 0;
                }
                if (still) Broadcast(message);
            });
        }
    }
    // Adding a server tries it first, with the key the household just typed.
    // A self-signed certificate is accepted at that moment, once, and its
    // fingerprint is kept: from then on only that certificate is.
    internal void AddServer(IWidgetPage from, string kind, string name, string url, string key) {
        string clean = WidgetServer.CleanUrl(url);
        if ((kind != "unraid" && kind != "proxmox") || clean == null || string.IsNullOrEmpty(key) || key.Length > 300) {
            from.Post(Result(false, "adresse ou clé invalide", null));
            return;
        }
        name = string.IsNullOrEmpty(name) ? new Uri(clean).Host : name.Trim();
        if (name.Length > 32) name = name.Substring(0, 32);
        var srv = new WidgetServer { Id = "s" + Guid.NewGuid().ToString("N").Substring(0, 10), Kind = kind, Name = name, Url = clean, Key = WidgetServer.Protect(key.Trim()) };
        ThreadPool.QueueUserWorkItem(_ => {
            try {
                string problem;
                string raw = WidgetFetch.Look(srv, out problem);
                if (raw == null && problem == "certificat non reconnu") {
                    var first = WidgetFetch.Send(srv, srv.Secret(), srv.Kind == "unraid" ? "/graphql" : "/api2/json/version", srv.Kind == "unraid" ? "{\"query\":\"query{vars{name}}\"}" : null);
                    if (first.SeenPin != null) { srv.Pin = first.SeenPin; raw = WidgetFetch.Look(srv, out problem); }
                }
                if (raw == null) { from.Post(Result(false, problem, null)); return; }
                lock (guard) { servers.Add(srv); SaveLocked(); srv.Due = DateTime.MinValue; }
                from.Post(Result(true, null, srv.Pin));
                Broadcast(ServersMessage());
            } catch (Exception e) {
                from.Post(Result(false, e.Message, null));
            }
        });
    }
    internal void RemoveServer(string id) {
        lock (guard) {
            servers.RemoveAll(s => s.Id == id);
            SaveLocked();
        }
        Broadcast(ServersMessage());
    }
    static string Result(bool ok, string error, string pin) {
        var m = new Dictionary<string, object> { {"t", "server-result"}, {"ok", ok} };
        if (error != null) m["error"] = error;
        if (!string.IsNullOrEmpty(pin)) m["fingerprint"] = pin.Length > 23 ? pin.Substring(0, 23) + "…" : pin;
        return WidgetFiles.Text(m);
    }
}

// ------------------------------------------------------------------- views

internal static class WidgetEnvironment {
    static Task<CoreWebView2Environment> created;
    static bool prepared;
    internal static string WebDir;
    // Once, before the first WebView2 control exists: the pages written out,
    // and the loader looked for beside this program, where the setup puts it.
    internal static void Prepare() {
        if (prepared) return;
        prepared = true;
        WebDir = WidgetFiles.ExtractWeb();
        try { CoreWebView2Environment.SetLoaderDllFolderPath(AppDomain.CurrentDomain.BaseDirectory); }
        catch (InvalidOperationException) {}   // already loaded: it was found anyway
    }
    internal static Task<CoreWebView2Environment> Get() {
        Prepare();
        if (created == null) created = CoreWebView2Environment.CreateAsync(null, Path.Combine(WidgetFiles.CacheDir, "WebView2"), null);
        return created;
    }
}

// One page in one WebView2: what it says comes out as Message, and nothing is
// posted to it before it has said it is listening.
internal sealed class WidgetView : IWidgetPage {
    readonly Control owner;
    readonly string page;
    internal readonly WebView2 View;
    volatile bool ready;
    internal event Action<Dictionary<string, object>> Message;

    internal WidgetView(Control owner, string page) {
        this.owner = owner;
        this.page = page;
        WidgetEnvironment.Prepare();
        View = new WebView2 { Dock = DockStyle.Fill, DefaultBackgroundColor = Color.Black };
        owner.Controls.Add(View);
    }
    internal async Task Start(bool tools) {
        var env = await WidgetEnvironment.Get();
        await View.EnsureCoreWebView2Async(env);
        var core = View.CoreWebView2;
        core.SetVirtualHostNameToFolderMapping(WidgetFiles.AppHost, WidgetEnvironment.WebDir, CoreWebView2HostResourceAccessKind.Deny);
        Directory.CreateDirectory(WidgetFiles.FilesDir);
        core.SetVirtualHostNameToFolderMapping(WidgetFiles.FilesHost, WidgetFiles.FilesDir, CoreWebView2HostResourceAccessKind.Allow);
        var settings = core.Settings;
        settings.AreDefaultContextMenusEnabled = tools;
        settings.AreDevToolsEnabled = tools;
        settings.IsStatusBarEnabled = false;
        settings.IsZoomControlEnabled = false;
        settings.AreBrowserAcceleratorKeysEnabled = tools;
        settings.IsGeneralAutofillEnabled = false;
        settings.IsPasswordAutosaveEnabled = false;
        // Our own pages and nothing else: a link inside a web widget does not
        // carry the board away, and nothing opens a window.
        core.NavigationStarting += (s, e) => {
            if (!e.Uri.StartsWith("https://" + WidgetFiles.AppHost + "/", StringComparison.OrdinalIgnoreCase)) e.Cancel = true;
        };
        core.NewWindowRequested += (s, e) => { e.Handled = true; };
        core.PermissionRequested += (s, e) => { e.State = CoreWebView2PermissionState.Deny; };
        core.WebMessageReceived += (s, e) => {
            if (!e.Source.StartsWith("https://" + WidgetFiles.AppHost + "/", StringComparison.OrdinalIgnoreCase)) return;
            Dictionary<string, object> m;
            try { m = WidgetFiles.Json().DeserializeObject(e.WebMessageAsJson) as Dictionary<string, object>; }
            catch (Exception) { return; }
            if (m == null) return;
            if (WidgetFiles.Get(m, "t") == "ready") ready = true;
            var handler = Message;
            if (handler != null) handler(m);
        };
        core.ProcessFailed += (s, e) => {
            // A renderer that died is replaced by loading the page again.
            ready = false;
            try { core.Reload(); } catch (Exception) {}
        };
        core.Navigate("https://" + WidgetFiles.AppHost + "/" + page + ".html");
    }
    public void Post(string json) {
        if (!ready || owner.IsDisposed || !owner.IsHandleCreated) return;
        try {
            owner.BeginInvoke((Action)(() => {
                if (View.IsDisposed || View.CoreWebView2 == null) return;
                try { View.CoreWebView2.PostWebMessageAsJson(json); } catch (Exception) {}
            }));
        } catch (InvalidOperationException) {}
    }
}

// The board's window: borderless, over the whole Portall screen, never in the
// taskbar, never taking the focus.
internal sealed class WidgetBoardForm : Form {
    const int WS_EX_TOOLWINDOW = 0x80, WS_EX_NOACTIVATE = 0x08000000;
    const int WM_WINDOWPOSCHANGING = 0x46, WM_MOUSEACTIVATE = 0x21, MA_NOACTIVATE = 3;
    const uint SWP_NOSIZE = 1, SWP_NOMOVE = 2, SWP_NOZORDER = 4, SWP_NOACTIVATE = 0x10;
    static readonly IntPtr HWND_BOTTOM = new IntPtr(1);
    [StructLayout(LayoutKind.Sequential)]
    struct WindowPos { public IntPtr hwnd, hwndInsertAfter; public int x, y, cx, cy; public uint flags; }
    [DllImport("user32.dll")] static extern bool SetWindowPos(IntPtr hwnd, IntPtr after, int x, int y, int cx, int cy, uint flags);

    internal bool StayBottom = true;
    internal WidgetBoardForm(Icon icon) {
        Text = "Portall Widgets";
        Icon = icon;
        FormBorderStyle = FormBorderStyle.None;
        ShowInTaskbar = false;
        StartPosition = FormStartPosition.Manual;
        BackColor = Color.Black;
    }
    protected override bool ShowWithoutActivation { get { return true; } }
    protected override CreateParams CreateParams {
        get { var cp = base.CreateParams; cp.ExStyle |= WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE; return cp; }
    }
    protected override void WndProc(ref Message m) {
        if (m.Msg == WM_MOUSEACTIVATE) { m.Result = new IntPtr(MA_NOACTIVATE); return; }
        // As a wallpaper, whatever asks to raise it, it stays at the bottom.
        if (m.Msg == WM_WINDOWPOSCHANGING && StayBottom && m.LParam != IntPtr.Zero) {
            var pos = (WindowPos)Marshal.PtrToStructure(m.LParam, typeof(WindowPos));
            pos.hwndInsertAfter = HWND_BOTTOM;
            pos.flags &= ~SWP_NOZORDER;
            Marshal.StructureToPtr(pos, m.LParam, false);
        }
        base.WndProc(ref m);
    }
    internal void Place(Rectangle bounds, string mode) {
        StayBottom = mode != "top";
        if (Bounds != bounds) Bounds = bounds;
        if (TopMost != (mode == "top")) TopMost = mode == "top";
        if (!Visible) Show();
        if (StayBottom) SetWindowPos(Handle, HWND_BOTTOM, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE);
    }
}

// The board on the Portall screen: shown while that screen exists and a
// layout has been saved, moved when the screen moves, and fed only while the
// panel is looking at the desktop.
internal sealed class WidgetBoard {
    internal static WidgetBoard Instance;
    readonly Icon icon;
    readonly System.Windows.Forms.Timer timer = new System.Windows.Forms.Timer { Interval = 2000 };
    WidgetBoardForm form;
    WidgetView view;
    string layout;
    string mode = "off";
    Rectangle screen = Rectangle.Empty;
    bool watched = true, attached, viewReady;
    internal WidgetEditorForm Editor;
    internal Action<string> Log;
    // What the Portall screen shows, for the panel's dock: "widgets" (the
    // board), "desktop" (put away from the panel) or "none" (no board to
    // show). Told whenever it moves.
    internal Action<string> ViewChanged;
    string lastView;
    internal string View {
        get { return screen == Rectangle.Empty || layout == null || mode == "off" ? "none" : parked ? "desktop" : "widgets"; }
    }
    void SayView() {
        string now = View;
        if (now == lastView) return;
        lastView = now;
        var handler = ViewChanged;
        if (handler != null) handler(now);
    }

    internal WidgetBoard(Icon icon) {
        this.icon = icon;
        layout = WidgetFiles.LoadLayout();
        if (layout != null) mode = WidgetFiles.ModeOf(layout);
        timer.Tick += (s, e) => Guarded();
        timer.Start();
        Check();
    }
    // A board that cannot be made says so once and stays away; it never
    // takes the program down from a timer.
    void Guarded() {
        try { Check(); }
        catch (Exception e) {
            timer.Stop();
            if (form != null) form.Hide();
            if (Log != null) Log("Widgets : le tableau est arrêté (" + e.Message + ").");
        }
    }
    internal Rectangle Screen { get { return screen; } }
    internal string Layout { get { return layout; } }

    internal string LayoutMessage() {
        return "{\"t\":\"layout\",\"layout\":" + (layout ?? "null") + ",\"screen\":[" + screen.Width + "," + screen.Height + "]}";
    }
    internal string ScreenMessage() {
        return WidgetFiles.Text(new Dictionary<string, object> { {"t", "screen"}, {"w", screen.Width}, {"h", screen.Height}, {"present", screen != Rectangle.Empty} });
    }
    internal void LayoutChanged(string text) {
        layout = text;
        mode = WidgetFiles.ModeOf(text);
        parked = false;   // a board just saved is a board somebody wants to see
        if (!timer.Enabled) timer.Start();
        Guarded();
        if (view != null) view.Post(LayoutMessage());
    }
    // "Ecran secondaire actif" / "En veille" from the picture's worker: while
    // the panel shows something else, the board stops asking for data.
    internal void SetWatched(bool value) {
        watched = value;
        Feed();
    }
    void Feed() {
        bool want = view != null && viewReady && form != null && form.Visible && watched;
        if (want == attached) return;
        attached = want;
        if (want) WidgetHub.Instance.Attach(view); else WidgetHub.Instance.Detach(view);
    }
    void Check() {
        try { CheckNow(); } finally { SayView(); }
    }
    void CheckNow() {
        Rectangle now = PortallDisplay.PortallBounds();
        if (now != screen) {
            screen = now;
            if (Editor != null && !Editor.IsDisposed) Editor.Post(ScreenMessage());
        }
        bool want = screen != Rectangle.Empty && layout != null && mode != "off" && !parked;
        if (!want) {
            if (form != null && form.Visible) form.Hide();
            Feed();
            return;
        }
        if (form == null) {
            form = new WidgetBoardForm(icon);
            view = new WidgetView(form, "board");
            view.Message += (m) => {
                if (WidgetFiles.Get(m, "t") == "ready") { viewReady = true; view.Post(LayoutMessage()); attached = false; Feed(); }
                else if (WidgetFiles.Get(m, "t") == "cmd") WidgetHub.Instance.Command(WidgetFiles.Get(m, "line"));
                else if (WidgetFiles.Get(m, "t") == "desktop" && Environment.TickCount - swipedAt < 2000) Park();
            };
            form.Place(screen, mode);
            Start();
        } else {
            form.Place(screen, mode);
        }
        Feed();
    }

    // ------------------------------------------------ touches from the panel
    // They arrive as fractions of the Portall screen. The board takes one
    // only where it is the window showing at that spot -- in wallpaper mode a
    // program's window over it keeps its own. If the local GUI has opted
    // into native desktop touch, non-widget contacts are routed there.
    // The dock remains available to switch back from a touch-enabled desktop.
    bool parked;
    int swipedAt = Environment.TickCount - 100000;
    readonly Dictionary<string, bool> gestures = new Dictionary<string, bool>();
    [StructLayout(LayoutKind.Sequential)] struct HitPoint { public int X, Y; }
    [DllImport("user32.dll")] static extern IntPtr WindowFromPoint(HitPoint point);
    [DllImport("user32.dll")] static extern IntPtr GetAncestor(IntPtr hwnd, uint flags);
    const uint GA_ROOT = 2;

    internal void Input(string line, Action<string> desktop) {
        string[] f = line.Split(' ');
        bool configured = layout != null && mode != "off" && screen != Rectangle.Empty;
        var inv = CultureInfo.InvariantCulture;
        if (f[0] == "view" && f.Length == 2) {
            if(configured){if (f[1] == "desktop") Park(); else if (f[1] == "widgets" && parked) Unpark();}
            return;
        }
        if (!configured || parked || !Showing()) {
            if (desktop != null) {
                if(f[0]=="tap"||f[0]=="move")desktop(line);
            } else if (configured && parked && f[0]=="swipe" && f.Length==5 && f[2]=="left") Unpark();
            return;
        }
        if (f[0] == "swipe" && f.Length == 5) {
            double x = double.Parse(f[3], inv), y = double.Parse(f[4], inv);
            bool on;
            if ((gestures.TryGetValue(f[1],out on)&&!on)||!OnBoard(x,y)) return;
            swipedAt = Environment.TickCount;
            view.Post(WidgetFiles.Text(new Dictionary<string, object> { {"t", "touch"}, {"k", "swipe"}, {"g", f[1]}, {"d", f[2]}, {"x", x}, {"y", y} }));
            return;
        }
        if (parked || !Showing()) return;
        if (f[0] == "tap" && f.Length == 3) {
            double x = double.Parse(f[1], inv), y = double.Parse(f[2], inv);
            if (OnBoard(x, y))
                view.Post(WidgetFiles.Text(new Dictionary<string, object> { {"t", "touch"}, {"k", "tap"}, {"x", x}, {"y", y} }));
            else if(desktop!=null)desktop(line);
        } else if (f[0] == "move" && f.Length == 6) {
            double x = double.Parse(f[2], inv), y = double.Parse(f[3], inv);
            bool on;
            if (!gestures.TryGetValue(f[1], out on)) {
                if (gestures.Count > 32) gestures.Clear();
                on = gestures[f[1]] = OnBoard(x, y);
            }
            if (on)
                view.Post(WidgetFiles.Text(new Dictionary<string, object> { {"t", "touch"}, {"k", "move"}, {"g", f[1]}, {"x", x}, {"y", y},
                                                                            {"dx", double.Parse(f[4], inv)}, {"dy", double.Parse(f[5], inv)} }));
            else if(desktop!=null)desktop(line);
        }
    }
    bool Showing() { return form != null && form.Visible && view != null && viewReady; }
    bool OnBoard(double x, double y) {
        var p = new HitPoint { X = screen.X + Math.Min(screen.Width - 1, (int)(x * screen.Width)),
                               Y = screen.Y + Math.Min(screen.Height - 1, (int)(y * screen.Height)) };
        IntPtr hit = WindowFromPoint(p);
        return hit != IntPtr.Zero && GetAncestor(hit, GA_ROOT) == form.Handle;
    }
    void Park() {
        if (parked) return;
        parked = true;
        Guarded();
        if (Log != null) Log("Widgets : le bureau Windows est affiché. Balayez vers la gauche sur l'écran pour revenir aux widgets.");
    }
    void Unpark() {
        parked = false;
        Guarded();
        if (view != null) view.Post("{\"t\":\"page\",\"page\":0,\"from\":\"right\"}");
    }

    async void Start() {
        try { await view.Start(false); }
        catch (Exception e) {
            if (Log != null) Log("Widgets : le tableau ne peut pas s'afficher (" + e.Message + ").");
            mode = "off";
            if (form != null) form.Hide();
        }
    }
}

// The editor's window, on the main screen.
internal sealed class WidgetEditorForm : Form {
    readonly WidgetView view;
    readonly WidgetBoard board;
    bool attached;

    internal WidgetEditorForm(Icon icon, WidgetBoard board) {
        this.board = board;
        Text = "Portall Widgets";
        Icon = icon;
        Size = new Size(1500, 940);
        MinimumSize = new Size(1000, 640);
        StartPosition = FormStartPosition.CenterScreen;
        BackColor = Color.FromArgb(12, 17, 28);
        view = new WidgetView(this, "editor");
        view.Message += OnMessage;
        Load += async (s, e) => {
            try { await view.Start(true); }
            catch (WebView2RuntimeNotFoundException) {
                MessageBox.Show(this, "Le composant WebView2 de Microsoft est absent de ce PC. Windows 11 l'apporte avec ses mises à jour ; " +
                                "sinon il s'installe depuis le site de Microsoft (« WebView2 Runtime »).", "Portall Widgets", MessageBoxButtons.OK, MessageBoxIcon.Warning);
                Close();
            } catch (Exception ex) {
                MessageBox.Show(this, "L'éditeur ne peut pas s'ouvrir : " + ex.Message, "Portall Widgets", MessageBoxButtons.OK, MessageBoxIcon.Warning);
                Close();
            }
        };
        FormClosed += (s, e) => { if (attached) WidgetHub.Instance.Detach(view); attached = false; };
    }
    internal void Post(string json) { view.Post(json); }
    // What to tell the household when a picture could not be had: our own
    // sentences as they are, anything else in a few words.
    static string Reason(Exception e) {
        while ((e is AggregateException || e is System.Reflection.TargetInvocationException) && e.InnerException != null) e = e.InnerException;
        if (e is IOException) return e.Message;
        if (e is System.Security.Authentication.AuthenticationException) return "L'add-on n'a pas le certificat appairé : refaites l'appairage dans Portall Display.";
        return "Échec : " + e.Message;
    }

    void OnMessage(Dictionary<string, object> m) {
        string t = WidgetFiles.Get(m, "t");
        if (t == "ready") {
            view.Post(board.LayoutMessage());
            view.Post(board.ScreenMessage());
            if (!attached) { attached = true; WidgetHub.Instance.Attach(view); }
        } else if (t == "save") {
            object layout;
            string ok = "true", error = null;
            try {
                if (!m.TryGetValue("layout", out layout) || !(layout is Dictionary<string, object>)) throw new IOException("disposition illisible");
                string text = WidgetFiles.Text(layout);
                if (text.Length > WidgetFiles.MaxLayout) throw new IOException("disposition trop grande");
                WidgetFiles.WriteAtomic(WidgetFiles.LayoutPath, text);
                board.LayoutChanged(text);
            } catch (Exception e) { ok = "false"; error = e.Message; }
            object revision;
            m.TryGetValue("revision", out revision);
            view.Post(WidgetFiles.Text(new Dictionary<string, object> {
                {"t","saved"}, {"ok",ok=="true"}, {"error",error}, {"revision",revision}
            }));
        } else if (t == "cmd") {
            WidgetHub.Instance.Command(WidgetFiles.Get(m, "line"));
        } else if (t == "server-add") {
            WidgetHub.Instance.AddServer(view, WidgetFiles.Get(m, "kind"), WidgetFiles.Get(m, "name"), WidgetFiles.Get(m, "url"), WidgetFiles.Get(m, "key"));
        } else if (t == "server-remove") {
            WidgetHub.Instance.RemoveServer(WidgetFiles.Get(m, "id"));
        } else if (t == "addon-files") {
            Task.Run(() => {
                Dictionary<string, object> reply;
                try { reply = new Dictionary<string, object> { {"t", "addon-files"}, {"ok", true}, {"items", WidgetAddon.Gallery()} }; }
                catch (Exception e) { reply = new Dictionary<string, object> { {"t", "addon-files"}, {"ok", false}, {"error", Reason(e)} }; }
                view.Post(WidgetFiles.Text(reply));
            });
        } else if (t == "addon-pick" || t == "link-pick") {
            string target = WidgetFiles.Get(m, "target"), source = WidgetFiles.Get(m, t == "addon-pick" ? "ref" : "url");
            Task.Run(() => {
                Dictionary<string, object> reply;
                try {
                    string url = t == "addon-pick" ? WidgetAddon.Fetch(source) : WidgetFiles.DownloadPicture(source);
                    reply = new Dictionary<string, object> { {"t", "picked"}, {"target", target}, {"url", url} };
                } catch (Exception e) { reply = new Dictionary<string, object> { {"t", "pick-error"}, {"error", Reason(e)} }; }
                view.Post(WidgetFiles.Text(reply));
            });
        } else if (t == "pick-image") {
            string target = WidgetFiles.Get(m, "target");
            using (var dialog = new OpenFileDialog { Title = "Choisir une image", Filter = "Images|*.png;*.jpg;*.jpeg;*.gif;*.webp;*.bmp" }) {
                if (dialog.ShowDialog(this) != DialogResult.OK) return;
                try {
                    string url = WidgetFiles.CopyPicture(dialog.FileName);
                    view.Post(WidgetFiles.Text(new Dictionary<string, object> { {"t", "picked"}, {"target", target}, {"url", url} }));
                } catch (Exception e) {
                    MessageBox.Show(this, e.Message, "Portall Widgets", MessageBoxButtons.OK, MessageBoxIcon.Warning);
                }
            }
        }
    }
}

internal static class WidgetSelfTest {
    // What can be checked without a screen or WebView2: the pages are inside
    // the program, the address and key checks, and Windows' encryption of a
    // key going and coming back.
    internal static bool Run() {
        foreach (string name in WidgetFiles.Pages) if (WidgetFiles.Resource("widgets/" + name) == null) return false;
        if (WidgetServer.CleanUrl("http://192.168.1.3/") != "http://192.168.1.3") return false;
        if (WidgetServer.CleanUrl("https://pve.lan:8006/api2") != "https://pve.lan:8006") return false;
        if (WidgetServer.CleanUrl("ftp://x") != null || WidgetServer.CleanUrl("http://user:pw@x") != null || WidgetServer.CleanUrl("192.168.1.3") != null) return false;
        var srv = new WidgetServer { Key = WidgetServer.Protect("secret-1234") };
        if (srv.Secret() != "secret-1234") return false;
        if (WidgetFiles.ModeOf("{\"display\":{\"mode\":\"top\"}}") != "top" || WidgetFiles.ModeOf("{}") != "wallpaper" || WidgetFiles.ModeOf("nope") != "wallpaper") return false;
        foreach (var q in WidgetFetch.UnraidQueries) if (q.Length != 2 || !q[1].StartsWith("query{", StringComparison.Ordinal)) return false;
        return true;
    }
}
