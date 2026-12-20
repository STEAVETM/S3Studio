using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Runtime.Versioning;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;

[assembly: AssemblyTitle("S3 Studio 2")]
[assembly: AssemblyDescription("S3 Studio 2 桌面剪辑工作台")]
[assembly: AssemblyProduct("S3 Studio 2")]
[assembly: AssemblyCompany("S3 Studio contributors")]
[assembly: AssemblyCopyright("S3 Studio contributors")]
[assembly: AssemblyVersion("2.0.32.0")]
[assembly: AssemblyFileVersion("2.0.32.0")]
[assembly: AssemblyInformationalVersion("2.0.32")]
[assembly: TargetFramework(".NETFramework,Version=v4.6.2")]

namespace S3Studio
{
    internal sealed class Request
    {
        public string Project, Legacy, Report;
        public bool Create, Library;
        public bool Smoke { get { return Report != null; } }

        public void Validate()
        {
            if (Library)
            {
                if (Project != null || Legacy != null || Create)
                    throw new ArgumentException("素材库无需指定工程。");
                return;
            }
            Project = Local(Project, ".s3proj");
            // Existing projects can still open for inspection. Creation and
            // legacy migration both populate a new project directory.
            if (Create) DiskSpace.Require(Project);
            if (!Create && !File.Exists(Project))
                throw new IOException("找不到工程文件，请检查位置或重新选择。");
            if (Legacy != null)
            {
                Legacy = Local(Legacy, ".db");
                if (!Create || !File.Exists(Legacy) ||
                    !String.Equals(Path.GetFileName(Legacy), "library.db", StringComparison.OrdinalIgnoreCase))
                    throw new IOException("请为新工程选择可信的旧版 library.db。");
            }
        }

        public static string Local(string path, string extension)
        {
            if (String.IsNullOrWhiteSpace(path) || !String.Equals(Path.GetExtension(path), extension,
                                                                  StringComparison.OrdinalIgnoreCase))
                throw new ArgumentException("请选择本地 " + extension + " 文件。");
            string full = Path.GetFullPath(path);
            if (full.StartsWith(@"\\") || full.IndexOf(':', 2) >= 0)
                throw new ArgumentException("请选择本机磁盘上的文件。");
            return full;
        }

        public static Request Parse(string[] args)
        {
            if (args.Length == 1 && args[0] == "--library")
                return new Request { Library = true };
            if (args.Length == 2 && args[0] == "--library-smoke")
            {
                var report = Local(args[1], ".json");
                if (File.Exists(report)) throw new ArgumentException("请指定新的测试报告文件。");
                return new Request { Library = true, Report = report };
            }
            var request = new Request();
            for (int i = 0; i < args.Length; i++)
            {
                if (args[i] == "--create") request.Create = true;
                else if (args[i] == "--legacy" && i+1 < args.Length) request.Legacy = args[++i];
                else if (args[i] == "--project" && i+1 < args.Length && request.Project == null)
                    request.Project = args[++i];
                else if (args[i] == "--smoke" && i+2 < args.Length && request.Project == null)
                {
                    request.Project = Local(args[++i], ".s3proj");
                    request.Report = Local(args[++i], ".json");
                    string prefix = Path.GetDirectoryName(request.Project) + Path.DirectorySeparatorChar;
                    if (request.Report.StartsWith(prefix, StringComparison.OrdinalIgnoreCase) ||
                        File.Exists(request.Report))
                        throw new ArgumentException("测试结果需要工程外的新 JSON 文件。");
                }
                else if (!args[i].StartsWith("--") && request.Project == null) request.Project = args[i];
                else throw new ArgumentException("启动参数无效。可直接打开 .s3proj 文件。");
            }
            return request;
        }
    }

    internal sealed class Recent
    {
        public string Name { get; set; }
        public string Path { get; set; }
        public string When { get; set; }

        static string Filename { get { return System.IO.Path.Combine(Program.Home, "RecentProjects.json"); } }

        public static List<Recent> Read()
        {
            try
            {
                return Program.Read<List<Recent>>(Filename)
                    .Where(r => r != null && !String.IsNullOrWhiteSpace(r.Name) && r.Path != null &&
                           r.Path == Request.Local(r.Path, ".s3proj")).Take(20).ToList();
            }
            catch { return new List<Recent>(); }
        }

        public static void Update(string path, string name)
        {
            // History is ancillary. A locked or read-only settings folder must
            // not keep an already opened project from being used or closed.
            try
            {
                using (var guard = new Mutex(false, @"Local\S3Studio2History"))
                {
                    try { if (!guard.WaitOne(750)) return; }
                    catch (AbandonedMutexException) { }
                    try
                    {
                        var entries = Read();
                        entries.RemoveAll(r => String.Equals(r.Path, path, StringComparison.OrdinalIgnoreCase));
                        if (name != null)
                            entries.Insert(0, new Recent { Name = name, Path = path,
                                When = DateTime.Now.ToString("yyyy-MM-dd HH:mm") });
                        DiskSpace.Require(Filename);
                        Program.Write(Filename, entries.Take(20).ToArray(), true);
                    }
                    finally { guard.ReleaseMutex(); }
                }
            }
            catch (DiskSpaceException) { if (name == null) throw; }
            catch (IOException) { }
            catch (UnauthorizedAccessException) { }
        }
    }

    internal static class Program
    {
        internal const string Product = "S3 Studio 2";
        internal static readonly string Root = AppDomain.CurrentDomain.BaseDirectory;
        internal static readonly string Home = Path.GetFullPath(
            Environment.GetEnvironmentVariable("S3STUDIO2_HOME") ??
            Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "S3Studio2"));
        internal static string Runtime;

        public static T Read<T>(string path)
        {
            if (new FileInfo(path).Length > 256 * 1024) throw new IOException("配置文件过大。");
            return new JavaScriptSerializer().Deserialize<T>(File.ReadAllText(path, Encoding.UTF8));
        }

        public static void Write(string path, object value, bool replace)
        {
            string temp = path + "." + Guid.NewGuid().ToString("N") + ".tmp";
            Directory.CreateDirectory(Path.GetDirectoryName(path));
            try
            {
                using (var file = new FileStream(temp, FileMode.CreateNew, FileAccess.Write, FileShare.None))
                using (var writer = new StreamWriter(file, new UTF8Encoding(false)))
                    writer.Write(new JavaScriptSerializer().Serialize(value));
                if (replace && File.Exists(path)) File.Replace(temp, path, null);
                else File.Move(temp, path);
            }
            finally { if (File.Exists(temp)) File.Delete(temp); }
        }

        [DllImport("dwmapi.dll")]
        static extern int DwmSetWindowAttribute(IntPtr handle, int attr, ref int value, int size);

        internal static void Theme(Form form)
        {
            form.Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
            form.HandleCreated += delegate {
                int on = 1;
                if (DwmSetWindowAttribute(form.Handle, 20, ref on, 4) != 0)
                    DwmSetWindowAttribute(form.Handle, 19, ref on, 4);
            };
        }

        static bool RuntimePresent()
        {
            try { Runtime = CoreWebView2Environment.GetAvailableBrowserVersionString(null); }
            catch { return false; }
            return !String.IsNullOrEmpty(Runtime);
        }

        [STAThread]
        static int Main(string[] args)
        {
            using (var running = new Mutex(false, @"Local\S3Studio2Running"))
            {
                bool prepare = args.Length == 1 && args[0] == "--prepare-runtime";
                bool picker = args.Length == 3 && args[0] == "--picker";
                bool smoke = prepare || picker || args.Contains("--smoke") || args.Contains("--library-smoke");
                Request request = null;
                try
                {
                    if (args.Length == 1 && args[0] == "--check-runtime") return RuntimePresent() ? 0 : 2;
                    Mutex migration;
                    if (Mutex.TryOpenExisting(@"Local\S3Studio2Migrating", out migration))
                    {
                        migration.Dispose();
                        throw new IOException("位置迁移正在进行，请完成后再打开软件。");
                    }
                    if (File.Exists(Path.Combine(Home, "MigrationPending.json")))
                        throw new IOException("上次位置切换尚未完成，请运行独立的 S3 Studio 迁移工具恢复原配置。");
                    if (prepare) { Bootstrap.Prepare(true); return 0; }
                    if (!picker && args.Length > 0) request = Request.Parse(args);
                    Application.EnableVisualStyles();
                    Application.SetCompatibleTextRenderingDefault(false);
                    if (picker) return Bootstrap.Pick(args[1], args[2]);
                    if (!RuntimePresent())
                        throw new InvalidOperationException("未检测到 Microsoft Edge WebView2 运行时。\n请安装微软 Evergreen WebView2 Runtime 后重新打开软件。");
                    // Create application folders only when a guarded write or
                    // the engine's startup handshake actually needs them.
                    if (!Bootstrap.Ready())
                    {
                        if (smoke) Bootstrap.Prepare(false);
                        else Bootstrap.ShowProgress();
                    }
                    if (request == null)
                    {
                        using (var center = new ProjectCenter())
                        {
                            center.Shown += UpdateDialog.OnStartup;
                            if (center.ShowDialog() != DialogResult.OK) return 0;
                            request = center.Selection;
                        }
                    }
                    request.Validate();
                    using (var window = new Workbench(request))
                    {
                        if (!smoke) window.Shown += UpdateDialog.OnStartup;
                        Application.Run(window);
                        if (window.Error != null) throw new InvalidOperationException(window.Error);
                    }
                    return 0;
                }
                catch (Exception ex)
                {
                    if (smoke)
                    {
                        if (request != null && request.Smoke && !File.Exists(request.Report))
                            try { Write(request.Report, new { ok = false, error = ex.Message }, false); }
                            catch { }
                    }
                    else MessageBox.Show(ex.Message, Product, MessageBoxButtons.OK, MessageBoxIcon.Warning);
                    return 1;
                }
            }
        }
    }
}
