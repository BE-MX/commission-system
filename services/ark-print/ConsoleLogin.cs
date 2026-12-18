using System;
using System.IO;
using System.Runtime.InteropServices;
using System.Security.Principal;

namespace ArkPrint
{
    internal interface ILoginTask
    {
        bool Enabled { get; }
        void SetEnabled(bool enabled);
    }

    // The management window requires elevation. Use the signed-in administrator's
    // interactive token, never a stored password or the printing service account.
    internal sealed class LoginTask : ILoginTask
    {
        const string Prefix = "LeShine.ArkPrint.Console.";
        const int InteractiveToken = 3;
        static readonly string Installed = Path.Combine(Environment.GetFolderPath(
            Environment.SpecialFolder.ProgramFiles), "LeShine Ark Print", "ArkPrint.exe");
        readonly string sid = WindowsIdentity.GetCurrent().User.Value;

        static dynamic Connect()
        {
            dynamic service = Activator.CreateInstance(Type.GetTypeFromProgID("Schedule.Service", true));
            service.Connect();
            return service;
        }

        static bool Owned(dynamic task)
        {
            dynamic actions = task.Definition.Actions;
            return actions.Count == 1 && actions[1].Type == 0 &&
                String.Equals(actions[1].Path, Installed, StringComparison.OrdinalIgnoreCase) &&
                actions[1].Arguments == "--tray";
        }

        dynamic Find(dynamic folder)
        {
            try
            {
                dynamic task = folder.GetTask(Prefix + sid);
                if (!Owned(task)) throw new InvalidOperationException();
                return task;
            }
            catch (COMException ex)
            {
                if (ex.ErrorCode != unchecked((int)0x80070002)) throw;
                return null;
            }
            catch (FileNotFoundException) { return null; }
        }

        public bool Enabled
        {
            get
            {
                dynamic task = Find(Connect().GetFolder(@"\"));
                return task != null && task.Enabled;
            }
        }

        internal dynamic Definition(dynamic service)
        {
            dynamic task = service.NewTask(0);
            task.RegistrationInfo.Description = "方舟打印助手 · 登录后显示任务栏通知区域图标";
            task.Principal.UserId = sid;
            task.Principal.LogonType = InteractiveToken;
            task.Principal.RunLevel = 1;
            task.Settings.ExecutionTimeLimit = "PT0S";
            task.Settings.DisallowStartIfOnBatteries = false;
            task.Settings.StopIfGoingOnBatteries = false;
            task.Settings.MultipleInstances = 2;
            task.Triggers.Create(9).UserId = sid;
            dynamic action = task.Actions.Create(0);
            action.Path = Installed;
            action.WorkingDirectory = Path.GetDirectoryName(Installed);
            action.Arguments = "--tray";
            return task;
        }

        public void SetEnabled(bool enabled)
        {
            dynamic service = Connect();
            dynamic root = service.GetFolder(@"\");
            dynamic current = Find(root);
            if (!enabled)
            {
                if (current != null) root.DeleteTask(Prefix + sid, 0);
                return;
            }
            if (!String.Equals(typeof(LoginTask).Assembly.Location, Installed, StringComparison.OrdinalIgnoreCase))
                throw new InvalidOperationException();
            root.RegisterTaskDefinition(Prefix + sid, Definition(service), current == null ? 2 : 4,
                                        sid, null, InteractiveToken);
        }

        internal static void RemoveInstalled()
        {
            dynamic root = Connect().GetFolder(@"\");
            dynamic tasks = root.GetTasks(0);
            for (int i = tasks.Count; i > 0; i--)
            {
                dynamic task = tasks[i];
                string name = task.Name;
                if (name.StartsWith(Prefix + "S-1-", StringComparison.OrdinalIgnoreCase) && Owned(task))
                    root.DeleteTask(name, 0);
            }
        }
    }
}
