#if SELFTEST
using System;
using System.Net;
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
            var c = new Config { Mode = "BOTH", Url = "https://testserver",
                Carrier = Console.ReadLine(), Printer = "Label USB" };
            Bridge.Save(c, Console.ReadLine(), Console.ReadLine());
            var p = Profile.Current();
            int copies = 0;
            var w = new Worker { Inspect = name => "", Spool = (data,name,title,valid) => {
                Verify(name == c.Printer && data.Length > 100 && valid());
                copies++;
            }};
            var api = new Hub(p, "SERVER");
            var start = api.Status();
            Verify(start.Jobs.Count == 2 && start.Jobs[0].Status == "pending" && !start.Sandbox);
            Bridge.Cancel(start.Jobs[1].Id);
            Bridge.Hold(c.Carrier, true);
            w.Tick(p);
            Verify(copies == 0 && api.Status().Holds[c.Carrier]);
            Bridge.Hold(c.Carrier, false);
            w.Tick(p);
            w.Tick(p);
            var end = api.Status();
            Verify(copies == 1 && end.Devices.Count == 2 && end.Jobs.Count == 2);
            Verify(end.Devices.Exists(row => row.Role == c.Carrier && row.Assigned && row.Online));
            Verify(end.Jobs.Exists(row => row.Status == "sent" && row.Printer == c.Printer && row.UpdatedAt.Length == 19));
            Verify(end.Jobs.Exists(row => row.Status == "cancelled"));
            Verify(new Hub(p,c.Carrier).Status().Devices.Count == 1);
            Console.WriteLine("OK");
        }
    }
}
#endif
