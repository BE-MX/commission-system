#if SELFTEST
using System;
using System.Collections.Generic;
using System.Text;
using System.Web.Script.Serialization;

namespace ArkPrint
{
    internal static class SelfTest
    {
        static int count;
        static void Assert(bool pass)
        {
            count++;
            if (!pass) throw new Exception("failed check " + count);
        }

        static void Reject(Action action)
        {
            try { action(); }
            catch (InvalidOperationException) { Assert(true); return; }
            throw new Exception("expected refusal");
        }

        sealed class Stub : Hub
        {
            public int Claims, Reports, Beats;
            public bool Lost, Sent, Offline;
            public Wire.Ticket Next;
            public Stub(Profile p) : base(p, p.Settings.Carrier) { }
            internal override Wire.Payload Post(string action, Dictionary<string,object> args = null)
            {
                var response = new Wire.Payload();
                if (action == "claim") { Claims++; response.job = Next; Next = null; }
                if (action == "heartbeat") Beats++;
                if (action == "finish")
                {
                    Reports++;
                    Sent = (bool)args["sent"];
                    if (Lost) throw new HubError(0,"Lost receipt");
                }
                if (Offline) throw new HubError(0,"Disconnected");
                return response;
            }
        }

        static Wire.Ticket Label()
        {
            return new Wire.Ticket { id = 10, receipt = new string('a', 64),
                pdf = Convert.ToBase64String(Encoding.ASCII.GetBytes("%PDF-fixture")) };
        }

        [STAThread]
        public static void Main(string[] args)
        {
            if (args.Length == 1 && args[0]=="integration") { PipeTransport.Check(); return; }
            Device.SelfTest();
            Console.WriteLine("PDFium and GDI in-memory tests passed");
            var c = Bridge.Load();
            c.Paused = false;
            c.Printer = "4BARCODE 4B-2074A";
            var key = Guid.NewGuid().ToString("N");
            Reject(() => Profile.Origin("http://office"));
            Reject(() => Profile.Origin("https://example.org/subdir"));
            Reject(() => Profile.Origin("https://user@example.org"));
            Reject(() => Bridge.Save(c, "", "short"));
            Bridge.Save(c,"",key);
            Assert(Bridge.Load().HasPrinterKey && !Bridge.Load().HasServerKey);
            Assert(!Encoding.UTF8.GetString(Store.Memory["Config"]).Contains(key));
            var other = Bridge.Load();
            other.Carrier = "FEDEX";
            Reject(() => Profile.Compose(other,"",""));
            other = Bridge.Load();
            other.Url = "https://example.org";
            Reject(() => Profile.Compose(other,"",""));
            var p = Profile.Current();
            var stub = new Stub(p) { Next = Label(), Lost = true };
            int printed = 0;
            var w = new Worker { Connect = (cfg,role) => stub, Inspect = name => "",
                Spool = (data,printer,title,valid) => { Assert(printer==c.Printer && valid()); printed++; } };
            Reject(() => w.Tick(p));
            Assert(printed == 1 && stub.Beats==1 && stub.Reports==1 && stub.Sent);
            Assert(Store.Get<Receipt>("Receipt").Sent);
            Reject(() => Bridge.Save(other,"",key));
            stub.Lost = false;
            var restarted = new Worker { Connect = w.Connect, Inspect = w.Inspect, Spool = w.Spool };
            restarted.Tick(p);
            Assert(stub.Reports==2 && printed==1 && Store.Get<Receipt>("Receipt")==null);
            int oldClaims = stub.Claims;
            p.Settings.Paused = true;
            restarted.Tick(p);
            Assert(oldClaims == stub.Claims);
            p.Settings.Paused = false;
            restarted.Inspect = name => "Offline";
            Reject(() => restarted.Tick(p));
            Assert(oldClaims == stub.Claims);
            restarted.Inspect = w.Inspect;
            stub.Next = Label();
            restarted.Spool = (data,printer,title,valid) => { throw new InvalidOperationException("Spool error"); };
            Reject(() => restarted.Tick(p));
            Assert(!stub.Sent && stub.Reports==3 && printed==1);
            stub.Offline = true;
            Reject(() => restarted.Tick(p));
            stub.Offline = false;
            stub.Next = Label();
            stub.Next.pdf = "Invalid";
            Reject(() => restarted.Tick(p));
            Assert(!stub.Sent && stub.Reports==4 && printed==1);
            stub.Next = Label();
            long elapsed = 0;
            restarted.Clock = () => elapsed;
            restarted.Spool = (data,printer,title,valid) => {
                Assert(valid());
                elapsed += 600L * System.Diagnostics.Stopwatch.Frequency;
                Assert(!valid());
                throw new InvalidOperationException("expired");
            };
            Reject(() => restarted.Tick(p));
            Assert(!stub.Sent && stub.Reports == 5);
            var wire = new JavaScriptSerializer().Deserialize<Wire>(
                "{\"code\":200,\"data\":{\"devices\":[{\"online\":true}],\"jobs\":[{\"id\":4294967297}],\"paused\":{\"DHL\":false}}}");
            Assert(wire.data.devices[0].online && wire.data.jobs[0].id==4294967297L && !wire.data.paused["DHL"]);
            Console.WriteLine("Configuration, queue, disconnect and restart checks passed: " + count);
        }
    }
}
#endif
