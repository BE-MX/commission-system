using System;
using System.Collections.Generic;
using System.Globalization;
using System.Net;
using System.Net.Http;
using System.Net.Http.Headers;
using System.Text;
using System.Text.RegularExpressions;
using System.Web.Script.Serialization;

namespace ArkPrint
{
    internal sealed class HubError : InvalidOperationException
    {
        public readonly int Code;
        public HubError(int code, string message) : base(message) { Code = code; }
    }

    internal sealed class Wire
    {
        public int code { get; set; }
        public Payload data { get; set; }
        internal sealed class Payload
        {
            public List<ChannelRow> channels { get; set; }
            public Dictionary<string,string> routes { get; set; }
            public string key { get; set; }
            public string submit_key { get; set; }
            public bool sandbox { get; set; }
            public List<Node> devices { get; set; }
            public List<Order> jobs { get; set; }
            public Dictionary<string,bool> paused { get; set; }
            public Ticket job { get; set; }
        }
        internal sealed class Node
        {
            public string device_id, device_name, role, printer, error, last_seen;
            public bool online, paused, assigned;
        }
        internal sealed class Order
        {
            public long id;
            public string channel, carrier, tracking_no, printer, status, error, created_at, updated_at, device_name;
        }
        internal sealed class Ticket
        {
            public long id;
            public string pdf, receipt;
            public bool test_source;
        }
    }

    internal class Hub
    {
#if SELFTEST
        static readonly HttpClient Client = new HttpClient(new PipeTransport());
#else
        static readonly HttpClient Client = new HttpClient(new HttpClientHandler {
            AllowAutoRedirect = false, UseCookies = false, UseDefaultCredentials = false
        }) { Timeout = TimeSpan.FromSeconds(20), MaxResponseContentBufferSize = 13 * 1024 * 1024 };
#endif
        public readonly Profile P;
        public readonly string Role;
        public string Error = "";
        public Hub(Profile p, string role) { P = p; Role = role; }

        static string Explain(int code)
        {
            switch (code)
            {
                case 401: case 403: return "未授权，请核对角色及对应的连接密钥。";
                case 404: return "未找到打印服务，请核对服务器地址及方舟后端版本。";
                case 409: return "设备或任务状态已变化，请刷新并核实当前接管设备与打印记录。";
                case 422: return "请求格式不匹配，请检查配置和服务版本。";
                case 429: return "服务器繁忙，稍后继续连接。";
                case 503: return "服务器暂不可用，请核对服务状态及渠道密钥配置。";
                default: return "方舟服务未正常响应，请检查服务器配置。";
            }
        }

        static string Failure(int status, string body)
        {
            // Do not echo validation inputs, credentials or arbitrary proxy responses.
            if (body.Length < 2048 && status >= 400 && status < 500)
            {
                try
                {
                    var error = new JavaScriptSerializer().Deserialize<Dictionary<string,object>>(body);
                    object value;
                    if (error != null && error.TryGetValue("detail", out value) && value is string &&
                        Regex.IsMatch((string)value, @"\A[一-鿿，。、：！？（）]{1,120}\z")) return (string)value;
                }
                catch (ArgumentException) { }
                catch (InvalidOperationException) { }
            }
            return Explain(status);
        }

        internal virtual Wire.Payload Post(string action, Dictionary<string,object> extra = null)
        {
            var c = P.Settings;
            var args = extra ?? new Dictionary<string,object>();
            if (action != "channels")
            {
                var row = Role == "SERVER" ? null : c.Bindings.Find(item => item.Code == Role);
                args["role"] = Role;
                args["device_id"] = c.DeviceId;
                args["device_name"] = c.DeviceName;
                args["version"] = "1.2.1";
                args["printer"] = row == null ? "" : row.Printer;
                args["paused"] = row != null && row.Paused;
                args["error"] = Error;
            }
            var json = new JavaScriptSerializer { MaxJsonLength = 13 * 1024 * 1024 };
            try
            {
                using (var req = new HttpRequestMessage(HttpMethod.Post, Profile.Origin(c.Url) + "/api/print-assistant/" + action))
                {
                    req.Headers.Authorization = new AuthenticationHeaderValue("Bearer", P.Key(Role));
                    req.Content = new StringContent(json.Serialize(args), Encoding.UTF8, "application/json");
                    using (var resp = Client.SendAsync(req).GetAwaiter().GetResult())
                    {
                        int status = (int)resp.StatusCode;
                        var body = resp.Content.ReadAsStringAsync().GetAwaiter().GetResult();
                        if (status != 200) throw new HubError(status, Failure(status, body) + "（HTTP " + status + "）");
                        var reply = json.Deserialize<Wire>(body);
                        if (reply == null || reply.code != 200 || reply.data == null)
                            throw new HubError(0, "服务器回执不完整，请核对接口地址和版本。");
                        return reply.data;
                    }
                }
            }
            catch (HubError) { throw; }
            catch (OperationCanceledException) { throw new HubError(0, "连接超时，请检查办公室网络。"); }
            catch (HttpRequestException) { throw new HubError(0, "连接失败，请检查服务器地址、网络和 HTTPS 证书。"); }
            catch (Exception) { throw new HubError(0, "无法解析方舟打印服务响应，请检查地址和版本。"); }
        }

        static string Beijing(string value)
        {
            DateTimeOffset time;
            return DateTimeOffset.TryParse(value, CultureInfo.InvariantCulture, DateTimeStyles.None, out time)
                ? time.ToOffset(TimeSpan.FromHours(8)).ToString("yyyy-MM-dd HH:mm:ss", CultureInfo.InvariantCulture) : "";
        }

        internal Snapshot Status()
        {
            var data = Post("status");
            if (data.devices == null || data.jobs == null || data.paused == null)
                throw new HubError(0, "打印服务返回的状态不完整，请检查版本。");
            var result = new Snapshot { Sandbox = data.sandbox, Holds = data.paused };
            if (data.channels != null) result.Channels = data.channels;
            if (data.routes != null) result.Routes = data.routes;
            foreach (var row in data.devices) result.Devices.Add(new DeviceRow {
                DeviceId = row.device_id, DeviceName = row.device_name, Role = row.role,
                Printer = row.printer ?? "", Error = row.error ?? "", Online = row.online, Assigned = row.assigned,
                Paused = row.paused, LastSeen = Beijing(row.last_seen)
            });
            foreach (var row in data.jobs) result.Jobs.Add(new JobRow {
                Id = row.id, Channel = row.channel ?? row.carrier, Carrier = row.carrier, TrackingNo = row.tracking_no ?? "",
                Printer = row.printer ?? "", Status = row.status, Error = row.error ?? "",
                CreatedAt = Beijing(row.created_at), UpdatedAt = Beijing(row.updated_at), DeviceName = row.device_name ?? ""
            });
            return result;
        }
    }
}
