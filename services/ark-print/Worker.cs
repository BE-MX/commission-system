using System;
using System.Collections.Generic;
using System.Globalization;
using System.Threading;

namespace ArkPrint
{
    internal sealed class Health
    {
        public string Error = "", LastContact = "", Revision = "";
    }

    // Persist the acknowledgement before reaching the driver. A restart can resend
    // an acknowledgement, never the PDF. The API independently fences each job.
    internal sealed class Receipt
    {
        public long Id;
        public string Token, Message, Url, DeviceId, DeviceName, Carrier, Printer;
        public bool Sent;

        // A 1.0 receipt stays in its original slot until acknowledged, even after upgrade.
        internal static IEnumerable<Receipt> Pending()
        {
            var legacy = Store.Get<Receipt>("Receipt");
            if (legacy != null) yield return legacy;
            // A claim can finish after an administrator has removed a binding.
            foreach (var name in Store.RuntimeNames())
            {
                if (!name.StartsWith("Receipt.", StringComparison.Ordinal)) continue;
                var receipt = Store.Get<Receipt>(name);
                if (receipt != null) yield return receipt;
            }
        }
    }

    internal sealed class Worker
    {
        internal Func<Profile,string,Hub> Connect = (profile, role) => new Hub(profile, role);
        internal Func<string,string> Inspect = Device.Check;
        internal Action<byte[],string,string,Func<bool>> Spool = Device.Print;
        internal Func<long> Clock = System.Diagnostics.Stopwatch.GetTimestamp;
        internal Func<bool> Stopping = () => false;
        string revision = "", lastError = "", lastContact = "";
        DateTime nextBeat = DateTime.MinValue;
        string deviceError = "";

        void Confirm(Profile p, Receipt receipt, string slot)
        {
            var c = p.Settings;
            if (receipt.Url != c.Url || c.DeviceId != receipt.DeviceId || !c.Local || !p.Keys.ContainsKey(receipt.Carrier))
                throw new InvalidOperationException("上次打印回执未送达，请恢复原服务器和打印渠道后再继续。");
            // Changing the selected printer must not make an outstanding receipt refer to a new queue.
            var original = new Profile { Settings = new Config { Url = receipt.Url, DeviceName = receipt.DeviceName,
                DeviceId = receipt.DeviceId }, Keys = { { receipt.Carrier, p.Key(receipt.Carrier) } } };
            original.Settings.Bindings.Add(new PrinterBinding { Code = receipt.Carrier, Printer = receipt.Printer });
            try
            {
                Connect(original, receipt.Carrier).Post("finish", new Dictionary<string,object> {
                    {"id", receipt.Id}, {"receipt", receipt.Token}, {"sent",receipt.Sent}, {"message",receipt.Message}
                });
            }
            catch (HubError ex)
            {
                if (ex.Code != 409) throw;
                Store.Put(slot, null);
                throw new InvalidOperationException("任务 #" + receipt.Id + " 回执已过期，请核实出纸和打印记录。");
            }
            Store.Put(slot, null);
        }

        void Dispatch(Profile p, PrinterBinding row, Wire.Ticket job, long started)
        {
            var c = p.Settings;
            if (job.id <= 0 || String.IsNullOrEmpty(job.receipt) || job.receipt.Length != 64)
                throw new InvalidOperationException("服务器未提供有效回执，未提交打印，请核对该任务。");
            var r = new Receipt { Id = job.id, Token = job.receipt, DeviceId = c.DeviceId, DeviceName = c.DeviceName,
                Url = c.Url, Printer = row.Printer, Carrier = row.Code, Message = "服务中断，无法确认打印结果，请核对是否已出纸。" };
            Store.Put("Receipt." + row.Code, r);
            try
            {
                // Leave a minute for the receipt before the hub's 7/10 minute deadlines.
                long limit = (job.test_source ? 360L : 540L) * System.Diagnostics.Stopwatch.Frequency;
                Func<bool> valid = () => {
                    var current = Profile.Current();
                    long age = Clock() - started;
                    return age >= 0 && age < limit &&
                        !Stopping() && current != null && current.Settings.Url == c.Url &&
                        current.Settings.DeviceId == c.DeviceId && current.Settings.Local &&
                        current.Settings.Bindings.Exists(item => item.Code == row.Code &&
                            item.Printer == row.Printer && !item.Paused) && current.Key(row.Code) == p.Key(row.Code);
                };
                if (!valid())
                    throw new InvalidOperationException("任务已过期、配置变更或服务停止，未打印，请核对后补打。");
                var pdf = Convert.FromBase64String(job.pdf);
                if (pdf.Length < 5 || pdf.Length > 8388608 || System.Text.Encoding.ASCII.GetString(pdf,0,5) != "%PDF-")
                    throw new InvalidOperationException("面单文件无效，未提交打印。");
                Spool(pdf, row.Printer, "Ark-" + row.Code + "-" + job.id, valid);
                r.Sent = true;
                r.Message = "";
            }
            catch (InvalidOperationException ex) { r.Message = ex.Message; }
            catch (Exception) { r.Message = "提交异常，请先核对打印机和实际出纸情况。"; }
            Store.Put("Receipt." + row.Code, r);
            Confirm(p, r, "Receipt." + row.Code);
            if (!r.Sent) throw new InvalidOperationException(r.Message);
        }

        static string Stamp()
        {
            return DateTimeOffset.UtcNow.ToOffset(TimeSpan.FromHours(8)).ToString("yyyy-MM-dd HH:mm:ss", CultureInfo.InvariantCulture);
        }

        internal void Tick(Profile p, string role)
        {
            bool beat = revision != p.Revision || DateTime.UtcNow >= nextBeat;
            var api = Connect(p, role);
            if (role == "SERVER")
            {
                if (beat) { api.Post("heartbeat"); lastContact = Stamp(); }
            }
            else
            {
                var row = p.Settings.Bindings.Find(item => item.Code == role);
                var legacy = Store.Get<Receipt>("Receipt");
                if (legacy != null && legacy.Carrier == role) Confirm(p, legacy, "Receipt");
                string slot = "Receipt." + role;
                var outstanding = Store.Get<Receipt>(slot);
                if (outstanding != null) Confirm(p, outstanding, slot);
                var check = Inspect(row.Printer) ?? "";
                api.Error = check;
                if (beat || check != deviceError)
                {
                    api.Post("heartbeat");
                    deviceError = check;
                    lastContact = Stamp();
                }
                if (check != "") throw new InvalidOperationException(check);
                if (!row.Paused && !Stopping())
                {
                    long started = Clock();
                    var ticket = api.Post("claim").job;
                    if (ticket != null) Dispatch(p, row, ticket, started);
                }
            }
            if (beat)
            {
                revision = p.Revision;
                nextBeat = DateTime.UtcNow.AddSeconds(20);
            }
        }

        // One loop per role: slow drivers and failed acknowledgements cannot delay another queue.
        internal void Run(ManualResetEvent stop)
        {
            var running = new Dictionary<string,Thread>();
            while (!stop.WaitOne(0))
            {
                try
                {
                    var p = Profile.Current();
                    if (p != null) foreach (string role in p.Roles())
                    {
                        Thread thread;
                        if (running.TryGetValue(role, out thread) && thread.IsAlive) continue;
                        string name = role;
                        thread = new Thread(() => new Worker().RunRole(stop, name)) { IsBackground = true };
                        running[name] = thread;
                        thread.Start();
                    }
                }
                catch (InvalidOperationException ex) { System.Diagnostics.Trace.TraceError(ex.Message); }
                stop.WaitOne(4000);
            }
            foreach (var thread in running.Values) thread.Join();
        }

        void RunRole(ManualResetEvent stop, string role)
        {
            Stopping = () => stop.WaitOne(0);
            DateTime nextReport = DateTime.MinValue;
            while (!Stopping())
            {
                string error = "";
                Profile p = null;
                try
                {
                    p = Profile.Current();
                    if (p == null || !(role == "SERVER" ? p.Settings.Server : p.Keys.ContainsKey(role))) return;
                    Tick(p, role);
                }
                catch (InvalidOperationException ex) { error = ex.Message; }
                catch (Exception) { error = "后台服务运行异常，请检查本机配置及网络。"; }
                if (p != null && (lastError != error || DateTime.UtcNow >= nextReport))
                {
                    try
                    {
                        Store.Put("Health." + role, new Health { Error = error, LastContact = lastContact, Revision = p.Revision });
                        nextReport = DateTime.UtcNow.AddSeconds(20);
                        lastError = error;
                    }
                    catch (InvalidOperationException ex) { System.Diagnostics.Trace.TraceError(ex.Message); }
                }
                stop.WaitOne(error == "" ? 2000 : 12000); // Idle poll every 2 s; back off after errors.
            }
        }
    }
}
