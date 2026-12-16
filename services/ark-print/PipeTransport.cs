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
            string firstKey = Bridge.Channel("WH-2", "Warehouse", true).key;
            Verify(Bridge.Channels(c.Url, firstKey)[0].Paused);
            Verify(Bridge.Channel("WH-2", "Second", false).key == null);
            string key = Bridge.Rotate("WH-2", false).key;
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
            c.Mode = "BOTH";
            Bridge.Save(c, admin, null);
            var test = Bridge.Channel("QR1", "Test station", true, true);
            Verify(!String.IsNullOrEmpty(test.key) && !String.IsNullOrEmpty(test.submit_key) && test.key != test.submit_key);
            Verify(Bridge.Channel("QR1", "QR labels", false).submit_key == null);
            var qrRow = Bridge.Channels(c.Url, test.key)[0];
            Verify(qrRow.test_source && qrRow.Paused && qrRow.Name == "QR labels");
            try { Bridge.Channels(c.Url, test.submit_key); Verify(false); }
            catch (HubError ex) { Verify(ex.Code == 401); }
            var source = Bridge.Rotate("QR1", true);
            Verify(source.key == null && source.submit_key != null && source.submit_key != test.submit_key);
            var printer = Bridge.Rotate("QR1", false);
            Verify(printer.submit_key == null && printer.key != null && printer.key != test.key);
            c.Bindings.Add(new PrinterBinding { Code = "QR1", Printer = "QR USB" });
            Bridge.Save(c, "", new Dictionary<string,string> { {"QR1",printer.key} });
            p = Profile.Current();
            Bridge.Hold("QR1", false);
            Verify(!api.Status().Channels.Find(ch => ch.Code == "QR1").CanRoute(code));
            try { Bridge.Route(code, "QR1"); Verify(false); }
            catch (HubError ex) { Verify(ex.Code == 409 && ex.Message.Contains("测试专用渠道")); }
            Verify(api.Status().Routes[code] == "WH-2");
            var qr = new Worker { Inspect = name => "", Spool = (data,name,title,valid) => {
                Verify(name == "QR USB" && data.Length > 100 && valid());
                copies++;
            }};
            qr.Tick(p, "QR1");
            Console.WriteLine("SUBMIT");
            Verify(Console.ReadLine() == "READY");
            var pending = api.Status();
            Verify(pending.Sandbox && pending.Jobs.Count == 1 && pending.Jobs[0].Carrier == "TEST" &&
                pending.Jobs[0].Channel == "QR1" && pending.Jobs[0].TrackingNo.Length > 0);
            Bridge.Hold("QR1", true);
            try { Bridge.Rotate("QR1", true); Verify(false); }
            catch (HubError ex) { Verify(ex.Code == 409); }
            Bridge.Cancel(pending.Jobs[0].Id);
            Bridge.Hold("QR1", false);
            Console.WriteLine("SUBMIT");
            Verify(Console.ReadLine() == "READY");
            qr.Tick(p, "QR1");
            qr.Tick(p, "QR1");
            var result = new Hub(p, "QR1").Status();
            Verify(copies == 3 && result.Jobs.Count == 2 && result.Jobs.Exists(j => j.Status == "cancelled") &&
                result.Jobs.Exists(j => j.Status == "sent" && j.Printer == "QR USB"));
            Console.WriteLine("OK");
        }
    }
}
#endif
