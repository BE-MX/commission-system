#if SELFTEST
using System;
using System.Net;
using System.Collections.Generic;
using System.Net.Http;
using System.Text;
using System.Threading;
using System.Threading.Tasks;

namespace ArkPrint
{
    // Check.exe only: run the exact wire serializers against the isolated ASGI application.
    internal class PipeTransport : HttpMessageHandler
    {
        static void Verify(bool ok)
        {
            if (!ok) throw new Exception("Isolated client/API contract failed");
        }
        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage req, CancellationToken cancel)
        {
            Verify(req.Method == HttpMethod.Post && req.RequestUri.Host == "testserver");
            Verify(req.Headers.Authorization.Scheme == "Bearer");
            var packet = await req.Content.ReadAsByteArrayAsync();
            Console.WriteLine(req.RequestUri.AbsolutePath + " " + req.Headers.Authorization.Parameter + " " + Convert.ToBase64String(packet));
            var fields = Console.ReadLine().Split(' ');
            return new HttpResponseMessage((HttpStatusCode)Int32.Parse(fields[0])) {
                Content = new ByteArrayContent(Convert.FromBase64String(fields[1]))
            };
        }
        public static void Check()
        {
            var c = new Config { Mode = "BOTH", Url = "https://testserver" };
            string code = Console.ReadLine(), admin = Console.ReadLine(), originalKey = Console.ReadLine();
            var original = new PrinterBinding { Code = code, Printer = "Label USB" };
            c.Bindings.Add(original);
            Bridge.Save(c, admin, new Dictionary<string,string> { {code, originalKey} });
            var mine = Bridge.Channels(c.Url, originalKey);
            Verify(mine.Count == 1 && mine[0].Code == code && mine[0].Builtin);
            Verify(Bridge.Channels(c.Url, admin).Count == 2);
            var p = Profile.Current();
            int copies = 0;
            var w = new Worker { Inspect = name => "", Spool = (data,name,title,valid) => {
                Verify(name == original.Printer && data.Length > 100 && valid());
                copies++;
            }};
            var api = new Hub(p, "SERVER");
            var start = api.Status();
            Verify(start.Jobs.Count == 2 && start.Jobs[0].Status == "pending" && !start.Sandbox);
            Bridge.Cancel(start.Jobs[1].Id);
            new Worker().Tick(p, "SERVER");
            Bridge.Hold(code, true);
            w.Tick(p, code);
            Verify(copies == 0 && api.Status().Holds[code]);
            Bridge.Hold(code, false);
            w.Tick(p, code);
            w.Tick(p, code);
            var end = api.Status();
            Verify(copies == 1 && end.Devices.Count == 2 && end.Jobs.Count == 2);
            Verify(end.Devices.Exists(row => row.Role == code && row.Assigned && row.Online));
            Verify(end.Jobs.Exists(row => row.Status == "sent" && row.Printer == original.Printer && row.UpdatedAt.Length == 19));
            Verify(end.Jobs.Exists(row => row.Status == "cancelled"));
            Verify(new Hub(p,code).Status().Devices.Count == 1);
            string firstKey = Bridge.Channel("WH-2", "Warehouse", true);
            Verify(Bridge.Channels(c.Url, firstKey)[0].Paused);
            Verify(Bridge.Channel("WH-2", "Second", false) == "");
            string key = Bridge.Rotate("WH-2");
            Verify(key != firstKey);
            var rows = Bridge.Channels(c.Url, key);
            Verify(rows.Count == 1 && rows[0].Name == "Second" && !rows[0].Builtin);
            try { Bridge.Route(code, "WH-2"); Verify(false); }
            catch (HubError ex) { Verify(ex.Code == 409 && ex.Message.Contains("请先恢复目标渠道")); }
            Bridge.Hold("WH-2", false);
            Bridge.Route(code, "WH-2");
            Verify(api.Status().Routes[code] == "WH-2");
            c.Bindings.Add(new PrinterBinding { Code = "WH-2", Printer = "Second USB" });
            Bridge.Save(c, "", new Dictionary<string,string> { {"WH-2",key} });
            Console.WriteLine("ISSUE");
            Verify(Console.ReadLine() == "READY");
            p = Profile.Current();
            w.Tick(p, code);
            Verify(copies == 1);
            var peer = new Worker { Inspect = name => "", Spool = (data,name,title,valid) => {
                Verify(name == "Second USB" && data.Length > 100 && valid());
                copies++;
            }};
            peer.Tick(p, "WH-2");
            var custom = new Hub(p,"WH-2").Status();
            Verify(copies == 2 && custom.Jobs.Count == 1 && custom.Jobs[0].Carrier == code &&
                custom.Jobs[0].Channel == "WH-2" && custom.Jobs[0].Status == "sent");
            Verify(new Hub(p,code).Status().Jobs.Count == 2);
            c.Mode = "PRINTER";
            Bridge.Save(c, "", null);
            var merged = Bridge.Read();
            Verify(merged.Channels.Count == 2 && merged.Jobs.Count == 3 && merged.Devices.Count == 2);
            Console.WriteLine("OK");
        }
    }
}
#endif
