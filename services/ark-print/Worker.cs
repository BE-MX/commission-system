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

        void Confirm(Profile p, Receipt receipt)
        {
            var c = p.Settings;
            if (receipt.Url != c.Url || c.DeviceId != receipt.DeviceId || !c.Local || receipt.Carrier != c.Carrier)
                throw new InvalidOperationException("上次打印回执未送达，请恢复原服务器和打印渠道后再继续。");
            // Changing the selected printer must not make an outstanding receipt refer to a new queue.
            var original = new Profile { Settings = new Config { Url = receipt.Url, DeviceName = receipt.DeviceName,
                DeviceId = receipt.DeviceId, Carrier = receipt.Carrier, Printer = receipt.Printer }, PrinterKey = p.PrinterKey };
            try
            {
                Connect(original, receipt.Carrier).Post("finish", new Dictionary<string,object> {
                    {"id", receipt.Id}, {"receipt", receipt.Token}, {"sent",receipt.Sent}, {"message",receipt.Message}
                });
            }
            catch (HubError ex)
            {
                if (ex.Code != 409) throw;
                Store.Put("Receipt", null);
                throw new InvalidOperationException("任务 #" + receipt.Id + " 回执已过期，请核实出纸和打印记录。");
            }
            Store.Put("Receipt", null);
        }

        void Dispatch(Profile p, Wire.Ticket job, long started)
        {
            var c = p.Settings;
            if (job.id <= 0 || String.IsNullOrEmpty(job.receipt) || job.receipt.Length != 64)
                throw new InvalidOperationException("服务器未提供有效回执，未提交打印，请核对该任务。");
            var r = new Receipt { Id = job.id, Token = job.receipt, DeviceId = c.DeviceId, DeviceName = c.DeviceName,
                Url = c.Url, Printer = c.Printer, Carrier = c.Carrier, Message = "服务中断，无法确认打印结果，请核对是否已出纸。" };
            Store.Put("Receipt", r);
            try
            {
                Func<bool> valid = () => {
                    var current = Profile.Current();
                    long age = Clock() - started;
                    return age >= 0 && age < 540L * System.Diagnostics.Stopwatch.Frequency &&
                        !Stopping() && current != null && current.Revision == p.Revision;
                };
                if (!valid())
                    throw new InvalidOperationException("任务已过期、配置变更或服务停止，未打印，请核对后补打。");
                var pdf = Convert.FromBase64String(job.pdf);
                if (pdf.Length < 5 || pdf.Length > 8388608 || System.Text.Encoding.ASCII.GetString(pdf,0,5) != "%PDF-")
                    throw new InvalidOperationException("面单文件无效，未提交打印。");
                Spool(pdf, c.Printer, "Ark-" + c.Carrier + "-" + job.id, valid);
                r.Sent = true;
                r.Message = "";
            }
            catch (InvalidOperationException ex) { r.Message = ex.Message; }
            catch (Exception) { r.Message = "提交异常，请先核对打印机和实际出纸情况。"; }
            Store.Put("Receipt", r);
            Confirm(p, r);
            if (!r.Sent) throw new InvalidOperationException(r.Message);
        }

        static string Stamp()
        {
            return DateTimeOffset.UtcNow.ToOffset(TimeSpan.FromHours(8)).ToString("yyyy-MM-dd HH:mm:ss", CultureInfo.InvariantCulture);
        }

        internal void Tick(Profile p)
        {
            var c = p.Settings;
            var outstanding = Store.Get<Receipt>("Receipt");
            if (outstanding != null) Confirm(p, outstanding);
            bool beat = revision != p.Revision || DateTime.UtcNow >= nextBeat;
            var errors = new List<string>();
            if (c.Server && beat)
            {
                try { Connect(p, "SERVER").Post("heartbeat"); lastContact = Stamp(); }
                catch (HubError ex) { errors.Add("管理端：" + ex.Message); }
            }
            if (c.Local)
            {
                var api = Connect(p, c.Carrier);
                var check = Inspect(c.Printer) ?? "";
                api.Error = check;
                if (beat || check != deviceError)
                {
                    api.Post("heartbeat");
                    deviceError = check;
                    lastContact = Stamp();
                }
                if (check != "") errors.Add(check);
                else if (!c.Paused && !Stopping())
                {
                    long started = Clock();
                    var ticket = api.Post("claim").job;
                    if (ticket != null) Dispatch(p, ticket, started);
                }
            }
            if (errors.Count > 0) throw new InvalidOperationException(String.Join(" ", errors));
            if (beat)
            {
                revision = p.Revision;
                nextBeat = DateTime.UtcNow.AddSeconds(20);
            }
        }

        internal void Run(ManualResetEvent stop)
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
                    if (p != null) Tick(p);
                }
                catch (InvalidOperationException ex) { error = ex.Message; }
                catch (Exception) { error = "后台服务运行异常，请检查本机配置及网络。"; }
                if (p != null && (lastError != error || DateTime.UtcNow >= nextReport))
                {
                    try
                    {
                        Store.Put("Health", new Health { Error = error, LastContact = lastContact, Revision = p.Revision });
                        nextReport = DateTime.UtcNow.AddSeconds(20);
                        lastError = error;
                    }
                    catch (InvalidOperationException ex) { System.Diagnostics.Trace.TraceError(ex.Message); }
                }
                stop.WaitOne(error == "" ? 4000 : 12000);
            }
        }
    }
}
