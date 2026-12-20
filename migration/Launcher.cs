using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.IO;
using System.Reflection;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using Microsoft.Win32;

[assembly: AssemblyTitle("S3 Studio 迁移工具")]
[assembly: AssemblyProduct("S3 Studio 迁移工具")]
[assembly: AssemblyVersion("2.0.32.0")]
[assembly: AssemblyFileVersion("2.0.32.0")]
[assembly: AssemblyInformationalVersion("2.0.32")]

namespace S3Studio
{
    internal static class Launcher
    {
        const string Uninstall = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\S3Studio2";
        internal static string Root, Version;
        internal static readonly string Home = Path.GetFullPath(Environment.GetEnvironmentVariable("S3STUDIO2_HOME")
            ?? Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "S3Studio2"));

        internal static bool Supported(string version)
        {
            return version == "2.0.31" || version == "2.0.32";
        }

        internal static void Detect()
        {
            using (var user = RegistryKey.OpenBaseKey(RegistryHive.CurrentUser, RegistryView.Registry64))
            using (var key = user.OpenSubKey(Uninstall))
            {
                string version = key == null ? null : key.GetValue("DisplayVersion") as string;
                if (!Supported(version) || !Equals(key.GetValue("DisplayName"), "S3 Studio 2"))
                    throw new IOException("此工具只支持当前账户正式安装的 S3 Studio 2.0.31 和 2.0.32。");
                string root = key.GetValue("InstallLocation") as string;
                if (String.IsNullOrEmpty(root) || root.Length <= 3 || root[1] != ':' || root[2] != '\\' ||
                    root.IndexOf(':', 2) >= 0 || Path.GetFullPath(root) != root)
                    throw new IOException("安装位置无效，请检查 S3 Studio 安装信息。");
                string exe = Path.Combine(root, "S3Studio2.exe");
                for (var dir = new DirectoryInfo(root); dir != null; dir = dir.Parent)
                    if (!dir.Exists || (dir.Attributes & FileAttributes.ReparsePoint) != 0)
                        throw new IOException("安装位置缺失或包含目录链接。");
                if (!File.Exists(exe) || (File.GetAttributes(exe) & FileAttributes.ReparsePoint) != 0 ||
                    FileVersionInfo.GetVersionInfo(exe).ProductVersion != version ||
                    FileVersionInfo.GetVersionInfo(exe).FileVersion != version + ".0" ||
                    (!File.Exists(Path.Combine(Home, "MigrationPending.json")) &&
                        File.Exists(Path.Combine(root, "isolated.test"))))
                    throw new IOException("安装记录与实际程序版本或位置不符，请先检查安装。");
                if (Root != null && (root != Root || version != Version))
                    throw new IOException("安装位置或版本发生了变化，请重新打开迁移工具。");
                Root = root;
                Version = version;
            }
        }

        internal static string[] Sources()
        {
            string profile = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
            string[] paths = { Root, Path.Combine(profile, "Documents", "S3 Studio Projects"),
                String.IsNullOrEmpty(Environment.GetEnvironmentVariable("S3STUDIO2_HOME"))
                ? Path.Combine(profile, "Videos", "S3 Studio Media") : Path.Combine(Home,"Media"),
                Path.Combine(Home,"Shared") };
            string file = Path.Combine(Home, "Preferences.json");
            if (File.Exists(file))
            {
                if (new FileInfo(file).Length > 262144 || (File.GetAttributes(file) & FileAttributes.ReparsePoint) != 0)
                    throw new IOException("无法安全读取当前首选项。");
                var fields = new JavaScriptSerializer().Deserialize<Dictionary<string, object>>(
                    File.ReadAllText(file, new UTF8Encoding(false, true)));
                int i = 0;
                foreach (string key in new[] { "workspace", "sharedFolder", "sharedIndex" })
                {
                    i++;
                    object value;
                    if (!fields.TryGetValue(key, out value)) continue;
                    if (!(value is string) || String.IsNullOrWhiteSpace((string)value))
                        throw new IOException("首选项中的目录无效，请先检查存储位置。");
                    paths[i] = (string)value;
                }
            }
            return paths;
        }

        [STAThread]
        public static int Main(string[] args)
        {
            if (args.Length != 0) return 1;
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            try
            {
                bool exclusive, idle;
                using (var guard = new Mutex(false, @"Local\S3Studio2Migrating", out exclusive))
                using (var running = new Mutex(false, @"Local\S3Studio2Running", out idle))
                {
                    Mutex patch;
                    if (Mutex.TryOpenExisting(@"Local\S3Studio2RunningPatch", out patch))
                    {
                        patch.Dispose();
                        throw new IOException("请先完成正在进行的更新。");
                    }
                    if (!exclusive || !idle)
                        throw new IOException("请先关闭其他迁移工具、S3 Studio 窗口和 MCP 服务。");
                    Detect();
                    using (var form = new MigrationWindow()) form.ShowDialog();
                }
                return 0;
            }
            catch (Exception ex)
            {
                MessageBox.Show(ex.Message, "S3 Studio · 迁移工具", MessageBoxButtons.OK, MessageBoxIcon.Warning);
                return 1;
            }
        }
    }

    internal static class Art
    {
        internal static readonly Color Canvas = Color.FromArgb(28, 28, 31), Panel = Color.FromArgb(42, 42, 47),
            Text = Color.FromArgb(246, 246, 248), Subtle = Color.FromArgb(178, 179, 189), Blue = Color.FromArgb(103, 178, 255);
    }

    internal sealed class ActionButton : Button
    {
        public float ScaleUnit;
        public bool Primary;
        public ActionButton()
        {
            FlatStyle = FlatStyle.Flat;
            FlatAppearance.BorderSize = 0;
            Cursor = Cursors.Hand;
            DoubleBuffered = true;
        }
        protected override void OnPaint(PaintEventArgs ev)
        {
            var g = ev.Graphics;
            bool hot = ClientRectangle.Contains(PointToClient(Cursor.Position));
            g.Clear(BackColor);
            g.SmoothingMode = SmoothingMode.AntiAlias;
            int d = (int)(16*ScaleUnit), x = 3, y = 3, right = Width-x-d-1, bottom = Height-y-d-1;
            using (var shape = new GraphicsPath())
            using (var brush = new SolidBrush(!Enabled ? Art.Panel : Primary
                ? (hot ? Color.FromArgb(0, 115, 233) : Color.FromArgb(0, 97, 210))
                : (hot ? Color.FromArgb(76,76,82) : Color.FromArgb(59,59,64))))
            using (var font = new Font("Microsoft YaHei UI", 14*ScaleUnit, Primary ? FontStyle.Bold :
                                        FontStyle.Regular, GraphicsUnit.Pixel))
            {
                shape.AddArc(x, y, d, d, 180, 90);
                shape.AddArc(right, y, d, d, 270, 90);
                shape.AddArc(right, bottom, d, d, 0, 90);
                shape.AddArc(x, bottom, d, d, 90, 90);
                shape.CloseFigure();
                g.FillPath(brush, shape);
                if (Focused && ShowFocusCues) using (var pen = new Pen(Art.Blue, 2)) g.DrawPath(pen, shape);
                TextRenderer.DrawText(g, Text, font, ClientRectangle, Enabled ? Art.Text : Art.Subtle,
                    TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter | TextFormatFlags.NoPrefix);
            }
        }
    }
}
