using Microsoft.Win32;
using System;
using System.Collections.Generic;
using System.Text.RegularExpressions;
using System.Security.AccessControl;
using System.Security.Cryptography;
using System.Security.Principal;
using System.Text;
using System.Web.Script.Serialization;

namespace ArkPrint
{
    // Console and Windows service run in separate profiles. Machine DPAPI is paired with restricted ACLs.
    internal static class Store
    {
        const string Root = @"SOFTWARE\LeShine\ArkPrint";
        const string Runtime = Root + @"\Runtime";
        static readonly byte[] Entropy = Encoding.UTF8.GetBytes("LeShine.ArkPrint.1");
#if SELFTEST
        internal static readonly System.Collections.Generic.Dictionary<string,byte[]> Memory =
            new System.Collections.Generic.Dictionary<string,byte[]>();
#endif
        internal static void Prepare()
        {
#if !SELFTEST
            foreach (var path in new [] { Root, Runtime })
            {
                var acl = new RegistrySecurity();
                acl.SetAccessRuleProtection(true, false);
                foreach (var sid in new[] { WellKnownSidType.BuiltinAdministratorsSid, WellKnownSidType.LocalSystemSid, WellKnownSidType.LocalServiceSid })
                {
                    var rights = sid != WellKnownSidType.LocalServiceSid ? RegistryRights.FullControl :
                        (RegistryRights.ReadKey | (path == Runtime ? RegistryRights.SetValue : 0));
                    acl.AddAccessRule(new RegistryAccessRule(new SecurityIdentifier(sid, null), rights, AccessControlType.Allow));
                }
                using (var key = Registry.LocalMachine.CreateSubKey(path, RegistryKeyPermissionCheck.ReadWriteSubTree,
                    RegistryOptions.None, acl)) { }
                using (var secured = Registry.LocalMachine.OpenSubKey(path, RegistryKeyPermissionCheck.ReadWriteSubTree,
                    RegistryRights.ChangePermissions | RegistryRights.ReadKey))
                    secured.SetAccessControl(acl);
            }
#endif
        }

        internal static string[] RuntimeNames()
        {
#if SELFTEST
            return new List<string>(Memory.Keys).ToArray();
#else
            try
            {
                using (var key = Registry.LocalMachine.OpenSubKey(Runtime))
                    return key == null ? new string[0] : key.GetValueNames();
            }
            catch (Exception) { throw new InvalidOperationException("无法检查待发送回执，请由管理员检查权限。"); }
#endif
        }

        internal static T Get<T>(string name) where T : class
        {
            try
            {
                byte[] bytes;
#if SELFTEST
                Memory.TryGetValue(name, out bytes);
#else
                using (var key = Registry.LocalMachine.OpenSubKey(name == "Config" ? Root : Runtime))
                    bytes = key == null ? null : key.GetValue(name) as byte[];
#endif
                if (bytes == null || bytes.Length == 0) return null;
                var plain = ProtectedData.Unprotect(bytes, Entropy, DataProtectionScope.LocalMachine);
                try { return new JavaScriptSerializer().Deserialize<T>(Encoding.UTF8.GetString(plain)); }
                finally { Array.Clear(plain, 0, plain.Length); }
            }
            catch (Exception) { throw new InvalidOperationException("无法读取本机的加密配置或打印回执，请由管理员检查权限。"); }
        }

        internal static void Put(string name, object value)
        {
            try
            {
                var bytes = new byte[0];
                if (value != null)
                {
                    var plain = Encoding.UTF8.GetBytes(new JavaScriptSerializer().Serialize(value));
                    try { bytes = ProtectedData.Protect(plain, Entropy, DataProtectionScope.LocalMachine); }
                    finally { Array.Clear(plain, 0, plain.Length); }
                }
#if SELFTEST
                Memory[name] = bytes;
#else
                using (var key = Registry.LocalMachine.OpenSubKey(name == "Config" ? Root : Runtime,
                       RegistryKeyPermissionCheck.ReadWriteSubTree, RegistryRights.SetValue | RegistryRights.QueryValues))
                {
                    if (key == null) throw new InvalidOperationException();
                    key.SetValue(name, bytes, RegistryValueKind.Binary);
                    key.Flush();
                }
#endif
            }
            catch (Exception) { throw new InvalidOperationException("无法保存本机设置或回执，请检查打印服务权限。"); }
        }
    }

    internal sealed class Profile
    {
        public Config Settings { get; set; }
        public string ServerKey { get; set; }
        public string PrinterKey { get; set; }
        public string Revision { get; set; }
        public Dictionary<string,string> Keys = new Dictionary<string,string>();
        public string Key(string role) { return role == "SERVER" ? ServerKey : Keys[role]; }
        internal static Profile Current()
        {
            var p = Store.Get<Profile>("Config");
            if (p != null && p.Settings.Local && p.Settings.Bindings.Count == 0 && p.PrinterKey != null)
            {
                var c = p.Settings;
                c.Bindings.Add(new PrinterBinding { Code = c.Carrier, Printer = c.Printer, Paused = c.Paused, HasKey = true });
                p.Keys.Add(c.Carrier, p.PrinterKey);
                p.PrinterKey = null;
            }
            return p;
        }

        internal IEnumerable<string> Roles()
        {
            if (Settings.Server) yield return "SERVER";
            foreach (var row in Settings.Bindings) yield return row.Code;
        }

        internal static bool ValidCode(string code)
        {
            return code != "SERVER" && Regex.IsMatch(code ?? "", @"\A[A-Z][A-Z0-9_-]{0,7}\z");
        }

        internal static string DiscoveryKey(string key) { return Secret(key, null, "连接"); }

        static string Secret(string supplied, string previous, string label)
        {
            string key = String.IsNullOrWhiteSpace(supplied) ? previous : supplied.Trim();
            if (String.IsNullOrEmpty(key) || key.Length < 32 || key.Length > 256)
                throw new InvalidOperationException("请填写方舟管理员提供的" + label + "密钥（32 至 256 位）。");
            foreach (char ch in key)
                if (ch < 33 || ch > 126) throw new InvalidOperationException("密钥不能包含空格或非英文字符。");
            return key;
        }

        internal static string Origin(string input)
        {
            Uri url;
            if (!Uri.TryCreate((input ?? "").Trim(), UriKind.Absolute, out url) ||
                url.Scheme != Uri.UriSchemeHttps || String.IsNullOrWhiteSpace(url.Host) ||
                url.AbsolutePath != "/" || url.Query != "" || url.UserInfo != "" || url.Fragment != "")
                throw new InvalidOperationException("请输入 HTTPS 服务器地址，例如 https://lan.leshine.cloud，地址中不要包含路径或账号。");
            return url.GetLeftPart(UriPartial.Authority);
        }

        internal static Profile Compose(Config input, string serverKey, Dictionary<string,string> printerKeys)
        {
            var old = Current();
            var c = new Config {
                Url = Origin(input.Url), Mode = input.Mode,
                DeviceId = old != null ? old.Settings.DeviceId : input.DeviceId
            };
            Guid id;
            if (!Guid.TryParseExact(c.DeviceId, "N", out id)) c.DeviceId = Guid.NewGuid().ToString("N");
            if (!c.Server && !c.Local) throw new InvalidOperationException("请先选择运行模式。");
            if (c.Local && input.Bindings.Count == 0) throw new InvalidOperationException("请至少绑定一个打印渠道。");
            bool same = old != null && old.Settings.Url == c.Url;
            var result = new Profile { Settings = c, Revision = Guid.NewGuid().ToString("N") };
            if (c.Server) result.ServerKey = Secret(serverKey, same ? old.ServerKey : null, "服务器管理");
            c.HasServerKey = c.Server;
            if (c.Local) foreach (var row in input.Bindings)
            {
                if (!ValidCode(row.Code) || result.Keys.ContainsKey(row.Code))
                    throw new InvalidOperationException("打印渠道无效或重复，请重新选择。");
                string printer = (row.Printer ?? "").Trim();
                if (printer.Length == 0 || printer.Length > 255 || printer.IndexOf('\0') >= 0)
                    throw new InvalidOperationException("请选择这台电脑已安装的打印机。");
                string supplied = null, previous = null;
                if (printerKeys != null) printerKeys.TryGetValue(row.Code, out supplied);
                if (same) old.Keys.TryGetValue(row.Code, out previous);
                string key = Secret(supplied, previous, row.Code + " 打印");
                if (key == result.ServerKey || result.Keys.ContainsValue(key))
                    throw new InvalidOperationException("管理端和每个打印渠道必须使用各自的密钥。");
                result.Keys.Add(row.Code, key);
                c.Bindings.Add(new PrinterBinding { Code = row.Code, Printer = printer, Paused = row.Paused, HasKey = true });
            }
            return result;
        }
    }
}
