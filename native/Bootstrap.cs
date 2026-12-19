using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Net;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Forms;

namespace S3Studio
{
    internal static class Bootstrap
    {
        const string PythonZip = "python-3.12.10-embed-amd64.zip";
        const string PythonHash = "4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3";
        const string PythonUrl = "https://www.python.org/ftp/python/3.12.10/" + PythonZip;
        static readonly string root = Program.Root;
        static readonly string script = Path.Combine(root, "bootstrap");
        static readonly string marker = Path.Combine(root, ".runtime-ready");
        static readonly string log = Path.Combine(root, "bootstrap.log");
        static readonly string cache = Path.Combine(Program.Home, "Downloads");
        static readonly string manifest = Path.Combine(script, "packed.sha256");
        static readonly string legacy = Path.Combine(script, "legacy.sha256");

        static string Hash(string path)
        {
            using (var file = File.OpenRead(path))
            using (var sha = SHA256.Create())
                return BitConverter.ToString(sha.ComputeHash(file)).Replace("-", "").ToLowerInvariant();
        }

        // Older offline installers placed an OBS archive beside the host. Never
        // traverse the user's OBS installation, recordings or profile directories.
        static void RetireLegacyArchive(Action<string> report)
        {
            var archive = new FileInfo(Path.Combine(root, "obs.zip"));
            try
            {
                if (!archive.Exists || archive.Length != 235774237 ||
                    (archive.Attributes & FileAttributes.ReparsePoint) != 0) return;
                if (Hash(archive.FullName) != "18a68c325adbda6f6082d5281021a8d1e35a6432842800618e8690b71925c107") return;
                archive.Delete();
                report("已移除旧安装包附带的 OBS 压缩文件。");
            }
            catch (IOException) { report("旧版归档暂时无法清理，已保留。"); }
            catch (UnauthorizedAccessException) { report("旧版归档不可写，已保留。"); }
        }

        static bool Matches(string list, bool pythonOnly = false)
        {
            int count = 0;
            foreach (var row in File.ReadLines(list))
            {
                string relative = row.Substring(66);
                if (pythonOnly && !relative.StartsWith("runtime/", StringComparison.Ordinal)) continue;
                string file = Path.Combine(root, relative);
                if (!File.Exists(file) || Hash(file) != row.Substring(0, 64)) return false;
                count++;
            }
            return count > 0;
        }

        public static bool Ready()
        {
            if (!File.Exists(marker)) return false;
            string current = File.ReadAllText(marker);
            string list = File.Exists(Path.Combine(root, "runtime", "python312._pth")) ? manifest : legacy;
            if (list == manifest && !File.Exists(Path.Combine(root, "runtime", "python312.zip"))) return false;
            if (Hash(list) != current) return false;
            return File.ReadLines(list).All(line => File.Exists(Path.Combine(root, line.Substring(66))));
        }

        internal sealed class Component
        {
            public string file { get; set; }
            public string label { get; set; }
            public long size { get; set; }
        }

        internal sealed class Progress
        {
            readonly Component[] items;
            readonly long total;
            public string Heading = "正在准备剪辑环境", FileName = "", Detail = "正在检查本机组件…", Count = "";
            public int Percent = -1;
            public Progress(string path)
            {
                items = new JavaScriptSerializer().Deserialize<Component[]>(File.ReadAllText(path));
                total = items.Sum(x => x.size);
                if (items.Length == 0 || total <= 0) throw new InvalidDataException("组件清单为空");
            }

            public void Update(string line)
            {
                if (!line.StartsWith("@component\t", StringComparison.Ordinal))
                {
                    Detail = line;
                    if (line == "运行环境已就绪。")
                    {
                        Heading = "剪辑环境已就绪";
                        Count = items.Length + " / " + items.Length;
                        FileName = "";
                        Percent = 100;
                    }
                    else if (line == "校验安装文件")
                    {
                        Heading = "正在校验安装文件";
                        FileName = "";
                        Detail = "所有组件已处理，正在核对文件完整性…";
                    }
                    return;
                }
                var parts = line.Split('\t');
                long done;
                if (parts.Length != 4 || !Int64.TryParse(parts[3], out done)) return;
                int i = Array.FindIndex(items, x => x.file == parts[1]);
                if (i < 0) return;
                var item = items[i];
                string phase = parts[2];
                done = Math.Max(0, Math.Min(done, item.size));
                Heading = phase + "   ·   " + item.label;
                FileName = item.file;
                Count = (i+1) + " / " + items.Length;
                Detail = item.size > 0 ? String.Format("当前文件  {0}%     {1:0.00} / {2:0.00} MiB",
                    done * 100 / item.size, done / 1048576.0, item.size / 1048576.0) : "当前文件  N/A";
                Percent = Math.Min(99, (int)((items.Take(i).Sum(x => x.size) + done)*100/total));
            }
        }

        static void Python(Action<string> report)
        {
            string file = Path.Combine(cache, PythonZip);
            Action<string, long> tick = (phase, bytes) => report("@component\t" + PythonZip + "\t" + phase + "\t" + bytes);
            if (!File.Exists(file) || Hash(file) != PythonHash)
            {
                ServicePointManager.SecurityProtocol |= SecurityProtocolType.Tls12;
                string part = file + "." + Guid.NewGuid().ToString("N");
                try
                {
                    tick("正在连接", 0);
                    var request = (HttpWebRequest)WebRequest.Create(PythonUrl);
                    request.Timeout = 45000;
                    request.ReadWriteTimeout = 45000;
                    using (var response = request.GetResponse())
                    using (var input = response.GetResponseStream())
                    using (var output = new FileStream(part, FileMode.CreateNew, FileAccess.Write, FileShare.None))
                    {
                        if (response.ResponseUri.Scheme != "https") throw new IOException("Python 下载地址无效");
                        var buf = new byte[131072];
                        var clock = Stopwatch.StartNew();
                        int n;
                        tick("下载中", 0);
                        while ((n = input.Read(buf, 0, buf.Length)) > 0)
                        {
                            if (output.Position + n > 11133606) throw new IOException("Python 压缩包大小异常");
                            output.Write(buf, 0, n);
                            if (clock.ElapsedMilliseconds >= 150)
                            {
                                tick("下载中", output.Position);
                                clock.Restart();
                            }
                        }
                        tick("校验中", output.Position);
                    }
                    if (Hash(part) != PythonHash) throw new IOException("Python 压缩包校验失败。");
                    if (File.Exists(file)) File.Delete(file);
                    File.Move(part, file);
                }
                finally { if (File.Exists(part)) File.Delete(part); }
            }
            else tick("使用缓存", new FileInfo(file).Length);
            tick("安装中", new FileInfo(file).Length);
            string target = Path.Combine(root, "runtime");
            Directory.CreateDirectory(target);
            using (var zip = ZipFile.OpenRead(file))
                foreach (var entry in zip.Entries)
                {
                    if (entry.Name != entry.FullName) throw new IOException("Python 文件名异常。");
                    if (entry.Name == "python312.zip") continue; // Shipped bytecode-only in both installers.
                    string output = Path.Combine(target, entry.Name);
                    entry.ExtractToFile(output, true);
                }
            if (!Matches(manifest, true)) throw new IOException("Python 运行时校验失败。");
        }

        static void Restore(Action<string> report)
        {
            Directory.CreateDirectory(cache);
            if (!Matches(manifest, true))
            {
                Python(report);
            }
            else report("@component\t" + PythonZip + "\t本机已就绪\t11133606");
            string python = Path.Combine(root, "runtime", "python.exe");
            var options = new ProcessStartInfo(python, "-I -B -X utf8 \"bootstrap\\prepare.pyc\" \"" + cache + "\"") {
                UseShellExecute=false, CreateNoWindow=true, WorkingDirectory=root,
                RedirectStandardOutput=true, StandardOutputEncoding=Encoding.UTF8,
                RedirectStandardError=true, StandardErrorEncoding=Encoding.UTF8
            };
            using (var worker = Process.Start(options))
            {
                var error = worker.StandardError.ReadToEndAsync();
                string line, last = "";
                while ((line = worker.StandardOutput.ReadLine()) != null) report(last = line);
                worker.WaitForExit();
                if (worker.ExitCode != 0)
                    throw new IOException(String.IsNullOrWhiteSpace(error.Result) ? last : error.Result);
            }
            report("校验安装文件");
            if (!Matches(manifest)) throw new IOException("组件校验失败，请重新准备运行环境。");
        }

        public static void Prepare(bool force, Action<string> progress = null)
        {
            using (var guard = new Mutex(false, @"Local\S3Studio2Runtime"))
            {
                try
                {
                    if (!guard.WaitOne(0))
                    {
                        if (progress != null) progress("正在等待另一窗口完成运行环境准备…");
                        guard.WaitOne();
                    }
                }
                catch (AbandonedMutexException) { }
                try
                {
                    if (!force && Ready()) return;
                    Action<string> report = line => {
                        File.AppendAllText(log, line + Environment.NewLine, Encoding.UTF8);
                        if (progress != null) progress(line);
                    };
                    try
                    {
                        File.WriteAllText(log, "", Encoding.UTF8);
                        report("检查本机组件…");
                        if (File.Exists(marker)) File.Delete(marker);
                        string list = manifest;
                        if (!File.Exists(Path.Combine(root, "runtime", "python312._pth")) && Matches(legacy))
                            list = legacy;
                        else
                        {
                            // Never put an embedded Python 3.12.10 stdlib on the
                            // 3.12.0 legacy interpreter's implicit zip search path.
                            string packedLibrary = Path.Combine(script, "python312.zip");
                            string installed = Path.Combine(root, "runtime", "python312.zip");
                            Directory.CreateDirectory(Path.GetDirectoryName(installed));
                            if (!File.Exists(installed) || Hash(installed) != Hash(packedLibrary))
                            {
                                string next = installed + "." + Guid.NewGuid().ToString("N");
                                try
                                {
                                    File.Copy(packedLibrary, next);
                                    if (File.Exists(installed)) File.Replace(next, installed, null);
                                    else File.Move(next, installed);
                                }
                                finally { if (File.Exists(next)) File.Delete(next); }
                            }
                            if (!Matches(manifest)) Restore(report);
                        }
                        RetireLegacyArchive(report);
                        File.WriteAllText(marker, Hash(list));
                        report("运行环境已就绪。");
                    }
                    catch (Exception ex)
                    {
                        report(ex.Message);
                        throw new IOException("运行环境未准备完成。请检查网络和可用空间，重新启动可继续。\n" +
                                              ex.Message + "\n日志位置 " + log, ex);
                    }
                }
                finally { guard.ReleaseMutex(); }
            }
        }

        public static void ShowProgress()
        {
            Exception failure = null;
            using (var window = new Form {
                Text=Program.Product, StartPosition=FormStartPosition.CenterScreen, ControlBox=false,
                FormBorderStyle=FormBorderStyle.FixedDialog, ClientSize=new Size(616,222),
                AutoScaleMode=AutoScaleMode.Dpi, Font=new Font("Microsoft YaHei UI",10),
                BackColor=Art.Canvas, ForeColor=Art.Text
            })
            {
                Program.Theme(window);
                var progress = new Progress(Path.Combine(script, "downloads.json"));
                var heading = new Label { AutoEllipsis=true, Left=26, Top=24, Width=455, Height=32,
                    Font=new Font(window.Font.FontFamily,13,FontStyle.Bold), Text=progress.Heading };
                var count = new Label { Left=478, Top=24, Width=110, Height=30, ForeColor=Art.Blue,
                    TextAlign=ContentAlignment.MiddleRight };
                var name = new Label { Left=26, Top=64, Width=562, Height=27, ForeColor=Art.Subtle, AutoEllipsis=true };
                var detail = new Label { Left=26, Top=97, Width=562, Height=25, Text=progress.Detail, AutoEllipsis=true };
                var bar = new ProgressBar { Style=ProgressBarStyle.Marquee, Left=28, Top=143, Width=560, Height=10 };
                var overall = new Label { Left=26, Top=167, Width=560, Height=28, ForeColor=Art.Subtle,
                    Text="总进度   N/A", TextAlign=ContentAlignment.MiddleRight };
                window.Controls.AddRange(new Control[]{ heading, count, name, detail, bar, overall });
                window.Shown += async delegate {
                    try
                    {
                        await Task.Run(() => Prepare(false, line => window.Invoke(new Action(() => {
                            progress.Update(line);
                            heading.Text = progress.Heading;
                            count.Text = progress.Count;
                            name.Text = progress.FileName;
                            detail.Text = progress.Detail;
                            if (progress.Percent >= 0)
                            {
                                bar.Style = ProgressBarStyle.Continuous;
                                bar.Value = progress.Percent;
                                overall.Text = "总进度   " + progress.Percent + "%";
                            }
                        }))));
                    }
                    catch (Exception ex) { failure = ex; }
                    window.Close();
                };
                window.ShowDialog();
            }
            if (failure != null) throw failure;
        }

        public static int Pick(string kind, string initial)
        {
            string[] result = new string[0];
            if (kind == "movie")
            {
                using (var dialog = new SaveFileDialog {
                    Title = "导出成片", InitialDirectory = Path.GetDirectoryName(initial),
                    FileName = Path.GetFileName(initial), Filter = "MP4 视频 (*.mp4)|*.mp4",
                    DefaultExt = "mp4", AddExtension = true, OverwritePrompt = true,
                    CheckPathExists = true, RestoreDirectory = true, ValidateNames = true,
                    DereferenceLinks = false
                })
                    if (dialog.ShowDialog() == DialogResult.OK) result = new[] { dialog.FileName };
            }
            else if (kind == "dir" || kind == "shared" || kind == "libraryExport")
            {
                using (var dialog = new FolderBrowserDialog {
                    Description=kind == "dir" ? "选择 OBS 录像文件夹" :
                        kind == "shared" ? "选择素材文件夹" : "选择导出位置（将新建独立文件夹）",
                    SelectedPath=initial, ShowNewFolderButton=true
                })
                    if (dialog.ShowDialog() == DialogResult.OK) result = new[] { dialog.SelectedPath };
            }
            else if (kind == "legacy" || kind == "file" || kind == "fine" || kind == "cover")
            {
                const string video = "*.mp4;*.m4v;*.mov;*.webm;*.mkv";
                const string images = "*.png;*.jpg;*.jpeg;*.webp;*.bmp";
                const string visual = video + ";" + images;
                const string audio = "*.mp3;*.flac;*.wav;*.m4a;*.ogg;*.opus;*.aac";
                using (var dialog = new OpenFileDialog {
                    Multiselect=kind != "legacy", InitialDirectory=initial, CheckFileExists=true,
                    Title=kind == "cover" ? "导入封面图片" : kind == "legacy" ? "迁移可信旧库 · 请选择旧选片台的 data/library.db" :
                        kind == "file" ? "选择一份或多份录像" : "导入视频、图片或音频",
                    Filter=kind == "cover" ? "图片|" + images : kind == "legacy" ? "旧版素材库|*.db" : kind == "file" ? "视频|" + video + ";*.ts;*.flv" :
                        "可用素材|" + visual + ";" + audio + "|画面|" + visual + "|音频|" + audio
                })
                    if (dialog.ShowDialog() == DialogResult.OK) result = dialog.FileNames;
            }
            else return 2;
            using (var output = new StreamWriter(Console.OpenStandardOutput(), new UTF8Encoding(false)))
                output.Write(new JavaScriptSerializer().Serialize(result));
            return 0;
        }
    }
}
