using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Net;
using System.Text;
using System.Threading.Tasks;

namespace S3Studio
{
    internal sealed class Ready
    {
        public string error { get; set; }
        public string url { get; set; }
        public string origin { get; set; }
        public string app { get; set; }
        public string instanceId { get; set; }
        public string projectId { get; set; }
        public string name { get; set; }
        public string path { get; set; }
        public string shutdownUrl { get; set; }
        public string shutdownKey { get; set; }
        public string uiKey { get; set; }
    }

    internal sealed class Engine : IDisposable
    {
        readonly Request request;
        readonly string readyPath;
        Process process;
        public Ready Info { get; private set; }
        public string Origin { get; private set; }
        public int Pid { get { return process.Id; } }
        public bool Running { get { return process != null && !process.HasExited; } }
        public bool LibraryStopped { get; private set; }

        public Engine(Request request)
        {
            this.request = request;
            readyPath = Path.Combine(Program.Home, "Run", Guid.NewGuid().ToString("N") + ".json");
        }

        static string Quote(string arg)
        {
            // All path arguments are full Windows filenames, never directories.
            if (arg.Contains("\"") || arg.EndsWith("\\"))
                throw new ArgumentException("工程路径无效。");
            return "\"" + arg + "\"";
        }

        public async Task StartAsync()
        {
            string python = Path.Combine(Program.Root, "runtime", request.Library ? "python.exe" : "pythonw.exe");
            string app = Path.Combine(Program.Root, request.Library ? "library_host.pyc" : "app.pyc");
            if (!File.Exists(python) || !File.Exists(app))
                throw new IOException("找不到随应用安装的剪辑引擎，请重新安装 S3 Studio 2。");
            Directory.CreateDirectory(Path.GetDirectoryName(readyPath));
            var args = new List<string> { "-I", "-B", "-X", "utf8", app };
            if (!request.Library) args.AddRange(new[] { "--project", request.Project });
            args.AddRange(new[] { "--ready", readyPath, "--parent", Process.GetCurrentProcess().Id.ToString() });
            if (request.Create) args.Add("--create");
            if (request.Legacy != null) args.AddRange(new[] { "--legacy", request.Legacy });
            if (request.Smoke) args.Add("--smoke");
            process = Process.Start(new ProcessStartInfo(python, String.Join(" ", args.Select(Quote))) {
                WorkingDirectory = Program.Root, UseShellExecute = false, CreateNoWindow = true });
            var elapsed = Stopwatch.StartNew();
            while (!File.Exists(readyPath))
            {
                if (!Running && !File.Exists(readyPath))
                    throw new IOException(request.Library ? "素材库未能启动，请检查安装文件和目录权限。" :
                        "剪辑引擎未能启动。请检查应用文件和工程目录权限。");
                if (elapsed.Elapsed > TimeSpan.FromMinutes(request.Legacy == null ? 2 : 30))
                    throw new TimeoutException(request.Library ? "打开素材库超时，请检查索引位置。" :
                        "打开工程超时，请检查磁盘空间和素材库位置。");
                await Task.Delay(70);
            }
            Ready info;
            try { info = Program.Read<Ready>(readyPath); }
            finally { DeleteReady(); }
            if (!String.IsNullOrEmpty(info.error)) throw new IOException(info.error);
            Uri entry;
            if (!Uri.TryCreate(info.url, UriKind.Absolute, out entry) || entry.Scheme != "http" ||
                entry.Host != "127.0.0.1" || entry.UserInfo.Length != 0 || entry.Port <= 0)
                throw new IOException("剪辑引擎返回了无效的本地地址。");
            Origin = entry.GetLeftPart(UriPartial.Authority);
            if (info.shutdownUrl != Origin + "/shutdown" || String.IsNullOrEmpty(info.shutdownKey) || !SameOrigin(info.url))
                throw new IOException("引擎返回的本地连接信息不完整。");
            if (request.Library)
            {
                if (info.app != "library" || info.origin != Origin || !String.IsNullOrEmpty(info.projectId))
                    throw new IOException("素材库没有连接到独立服务。");
            }
            else if (String.IsNullOrEmpty(info.instanceId) || String.IsNullOrEmpty(info.projectId) ||
                String.IsNullOrWhiteSpace(info.name) ||
                !String.Equals(Path.GetFullPath(info.path), request.Project, StringComparison.OrdinalIgnoreCase))
                throw new IOException("剪辑引擎与当前工程不匹配。");
            Info = info;
        }

        public bool SameOrigin(string url)
        {
            Uri value;
            return Origin != null && Uri.TryCreate(url, UriKind.Absolute, out value) &&
                value.UserInfo.Length == 0 && value.AbsolutePath == "/" &&
                value.GetLeftPart(UriPartial.Authority) == Origin;
        }

        public async Task StopAsync()
        {
            // A close during initialisation may race the ready handoff.
            for (int i = 0; Info == null && Running && i < 40; i++) await Task.Delay(75);
            if (!Running) return;
            if (Info == null)
            {
                if (request.Library) await Task.Run((Action)StopLibrary);
                return;
            }
            await Task.Run(delegate {
                bool acknowledged = false;
                try
                {
                    var post = (HttpWebRequest)WebRequest.Create(Info.shutdownUrl);
                    post.Proxy = null;
                    post.AllowAutoRedirect = false;
                    post.Timeout = post.ReadWriteTimeout = 2500;
                    post.Method = "POST";
                    post.Headers["Origin"] = Origin;
                    post.Headers["X-Local-Key"] = Info.shutdownKey;
                    post.ContentType = "application/json";
                    var data = Encoding.UTF8.GetBytes(request.Library ? "{}" : "{\"op\":\"shutdown\"}");
                    post.ContentLength = data.Length;
                    using (var stream = post.GetRequestStream()) stream.Write(data, 0, data.Length);
                    using (var response = (HttpWebResponse)post.GetResponse())
                        acknowledged = (int)response.StatusCode >= 200 && (int)response.StatusCode < 300;
                }
                catch (WebException) { }
                catch (IOException) { }
                bool exited = process.WaitForExit(8000);
                if (request.Library)
                {
                    if (!exited) StopLibrary();
                    LibraryStopped = acknowledged && exited && process.ExitCode == 0;
                }
            });
        }

        void StopLibrary()
        {
            // Only the standalone child created by this window. Project engines
            // finish their own writes and rely on the existing parent-PID guard.
            if (!Running) return;
            try { process.Kill(); }
            catch (InvalidOperationException) { if (Running) throw; }
            if (!process.WaitForExit(2500)) throw new IOException("素材库服务没有退出。");
        }

        void DeleteReady()
        {
            try { File.Delete(readyPath); }
            catch (IOException) { }
            catch (UnauthorizedAccessException) { }
        }

        public void Dispose()
        {
            DeleteReady();
            if (process != null) process.Dispose();
        }
    }
}
