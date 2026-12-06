// SPDX-License-Identifier: MIT
// Copyright (c) 2024-2026 youkorr
// Part of Portall: https://github.com/youkorr/esphome_esp-video
//
// Runs the shipped PortallWidgets.cs without Windows, for tools/checkwidgetshost.py:
// the server half (asking Unraid and Proxmox, pinning a certificate, keeping a
// key encrypted) and the self-test, against stand-in servers. The two calls it
// makes into the rest of the program are stood in for below.
using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Threading;
using System.Web.Script.Serialization;

public static class PortallDisplay {
    public static bool PcCommandAllowed(string line) { return line == "media playpause"; }
    public static Rectangle PortallBounds() { return Rectangle.Empty; }
}

sealed class RecordingPage : IWidgetPage {
    internal readonly List<string> Lines = new List<string>();
    public void Post(string json) { lock (Lines) Lines.Add(json); }
    internal string[] Snapshot() { lock (Lines) return Lines.ToArray(); }
}

static class HostTest {
    static string Json(object o) { return new JavaScriptSerializer { MaxJsonLength = 8 * 1024 * 1024 }.Serialize(o); }
    static int Main(string[] a) {
        if (a[0] == "selftest") { Console.WriteLine(WidgetSelfTest.Run() ? "ok" : "fail"); return 0; }
        if (a[0] == "look") {
            var srv = new WidgetServer { Id = "t", Kind = a[1], Name = "t", Url = WidgetServer.CleanUrl(a[2]),
                                         Key = WidgetServer.Protect(a[3]), Pin = a.Length > 4 ? a[4] : null };
            string problem;
            string raw = WidgetFetch.Look(srv, out problem);
            Console.WriteLine(Json(new Dictionary<string, object> { {"raw", raw}, {"problem", problem} }));
            return 0;
        }
        if (a[0] == "add") {
            var page = new RecordingPage();
            WidgetHub.Instance.Attach(page);
            WidgetHub.Instance.AddServer(page, a[1], a[4], a[2], a[3]);
            DateTime end = DateTime.UtcNow.AddSeconds(25);
            bool result = false, data = false;
            while (DateTime.UtcNow < end && !(result && data)) {
                Thread.Sleep(200);
                foreach (string line in page.Snapshot()) {
                    result = result || line.StartsWith("{\"t\":\"server-result\"", StringComparison.Ordinal);
                    data = data || line.StartsWith("{\"t\":\"server\"", StringComparison.Ordinal);
                }
                if (result && Array.Exists(page.Snapshot(), l => l.Contains("\"ok\":false") && l.StartsWith("{\"t\":\"server-result\"", StringComparison.Ordinal))) break;
            }
            WidgetHub.Instance.Detach(page);
            Console.WriteLine(Json(new Dictionary<string, object> {
                {"lines", page.Snapshot()},
                {"stored", File.Exists(WidgetFiles.ServersPath) ? File.ReadAllText(WidgetFiles.ServersPath) : null},
            }));
            return 0;
        }
        return 2;
    }
}
