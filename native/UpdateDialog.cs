using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Net.Http;
using System.Reflection;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace S3Studio
{
    internal sealed class UpdateDialog : Form
    {
        static readonly Version Current = new Version(Assembly.GetExecutingAssembly().GetName().Version.ToString(3));
        static Task<UpdateFeed> startup;
        static bool notified, asked;
        readonly bool automatic;
        protected override bool ShowWithoutActivation { get { return automatic; } }
        readonly float scale;
        readonly Label status, detail;
        readonly ActionButton action;
        CancellationTokenSource checking;
        string releasePage;

        public static void Check(Form owner, float scale)
        {
            using (var dialog = new UpdateDialog(scale)) dialog.ShowDialog(owner);
        }

        static bool EnabledAtLaunch(Form owner)
        {
            bool? choice = Settings.Load().autoCheckUpdates;
            if (choice.HasValue || asked) return choice == true;
            asked = true;
            using (var gate = new Mutex(false, @"Local\S3Studio2UpdateChoice"))
            {
                try { if (!gate.WaitOne(0)) return false; }
                catch (AbandonedMutexException) { }
                try
                {
                    string version = Settings.Version();
                    choice = Settings.Load().autoCheckUpdates;
                    if (choice.HasValue) return choice.Value;
                    float scale;
                    using (var g = owner.CreateGraphics()) scale = g.DpiX / 96f;
                    using (var prompt = new UpdateDialog(scale, choose: true))
                    {
                        var answer = prompt.ShowDialog(owner);
                        if (answer != DialogResult.Yes && answer != DialogResult.No) return false;
                        try { Settings.RememberUpdates(answer == DialogResult.Yes, version); }
                        catch (Exception)
                        {
                            MessageBox.Show(owner, "更新偏好未保存。可在首选项中重新设置。", Program.Product,
                                            MessageBoxButtons.OK, MessageBoxIcon.Warning);
                            return false;
                        }
                        return answer == DialogResult.Yes;
                    }
                }
                finally { gate.ReleaseMutex(); }
            }
        }

        // Reuse the same request if the user opens a project while the centre is checking.
        public static async void OnStartup(object sender, EventArgs args)
        {
            var owner = (Form)sender;
            try
            {
                if (notified) return;
                if (startup == null)
                {
                    DiskSpace.Require(Program.Home);
                    bool enabled = EnabledAtLaunch(owner);
                    startup = Task.Run(async () => {
                        using (var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(15)))
                            return await UpdateFeed.CheckStartupAsync(enabled, Program.Home, Current, timeout.Token,
                                beforeWrite: () => DiskSpace.Require(Program.Home));
                    });
                }
                var feed = await startup;
                if (feed == null || notified || owner.IsDisposed || !owner.Visible || !owner.Enabled ||
                    Settings.Load().autoCheckUpdates != true) return;
                notified = true;
                using (var g = owner.CreateGraphics())
                {
                    var dialog = new UpdateDialog(g.DpiX / 96f, feed);
                    dialog.Show(owner);
                }
            }
            catch (Exception) { /* Startup is silent. A manual check reports connection errors. */ }
        }

        UpdateDialog(float scale, UpdateFeed available = null, bool choose = false)
        {
            automatic = available != null;
            this.scale = scale;
            Text = Program.Product + "   ·   检查更新";
            Program.Theme(this);
            StartPosition = FormStartPosition.CenterParent;
            FormBorderStyle = FormBorderStyle.FixedDialog;
            MaximizeBox = MinimizeBox = false;
            AutoScaleMode = AutoScaleMode.None;
            BackColor = Art.Canvas;
            DoubleBuffered = true;
            ClientSize = new Size(P(488), P(262));
            Caption(Program.Product, 83, 20, 20, Art.Text, true);
            Caption("当前版本  " + Current, 84, 49, 13, Art.Subtle);
            if (choose)
            {
                Text = Program.Product + "   ·   软件更新";
                Caption("要自动检查更新吗？", 25, 96, 19, Art.Text, true);
                Caption("启动时从 GitHub 检查新版本，成功后 24 小时内不再检查。", 26, 128, 14, Art.Text);
                Caption("仅提示新版本，不会自动下载或安装。可在首选项中更改。", 26, 156, 13, Art.Subtle);
                ButtonAt("仅手动检查", 169, 140).DialogResult = DialogResult.No;
                ButtonAt("开启自动检查", 316, 148).DialogResult = DialogResult.Yes;
                KeyPreview = true;
                KeyDown += (sender, e) => { if (e.KeyCode == Keys.Escape) Close(); };
                return;
            }
            status = Caption("正在检查更新…", 25, 96, 19, Art.Blue, true);
            detail = Caption("正在从 GitHub 获取正式版信息。", 26, 130, 14, Art.Subtle);
            Caption("不会自动下载或安装。", 26, 164, 13, Art.Subtle);
            var close = ButtonAt("关闭", 224, 96);
            close.DialogResult = DialogResult.Cancel;
            if (automatic) close.Click += delegate { Close(); };
            CancelButton = close;
            action = ButtonAt("查看发布页", 326, 138);
            action.Primary = true;
            action.Visible = false;
            action.Click += delegate {
                if (releasePage == null) StartCheck();
                else
                {
                    try { Process.Start(new ProcessStartInfo(releasePage) { UseShellExecute = true }); }
                    catch (System.ComponentModel.Win32Exception)
                    {
                        MessageBox.Show(this, "无法打开浏览器。可手动访问以下地址。\n" + releasePage,
                            Text, MessageBoxButtons.OK, MessageBoxIcon.Information);
                    }
                }
            };
            if (automatic) ShowResult(available, null);
            else Shown += delegate { StartCheck(); };
            FormClosed += delegate { if (checking != null) checking.Cancel(); };
        }

        int P(int n) { return (int)Math.Round(n * scale); }

        Label Caption(string text, int x, int y, int size, Color ink, bool bold = false)
        {
            var label = new Label { Text = text, Bounds = new Rectangle(P(x), P(y), P(466-x), P(29)),
                TextAlign = ContentAlignment.MiddleLeft, ForeColor = ink, AutoEllipsis = true,
                Font = new Font("Microsoft YaHei UI", size * scale, bold ? FontStyle.Bold : FontStyle.Regular,
                                GraphicsUnit.Pixel) };
            Controls.Add(label);
            return label;
        }

        ActionButton ButtonAt(string text, int x, int width)
        {
            var button = new ActionButton { Text = text, ScaleUnit = scale, BackColor = Art.Canvas,
                Bounds = new Rectangle(P(x), P(198), P(width), P(44)) };
            Controls.Add(button);
            return button;
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            Art.Prepare(e.Graphics, scale);
            Art.Brand(e.Graphics, 28, 25);
            using (var line = new Pen(Art.Border, 1 / scale)) e.Graphics.DrawLine(line, 28, 86, 460, 86);
        }

        async void StartCheck()
        {
            if (checking != null) return;
            action.Visible = false;
            status.Text = "正在检查更新…";
            status.ForeColor = Art.Blue;
            detail.Text = "正在从 GitHub 获取正式版信息。";
            UpdateFeed feed = null;
            string error = null;
            using (checking = new CancellationTokenSource(TimeSpan.FromSeconds(15)))
            {
                var token = checking.Token;
                try { feed = await Task.Run(() => UpdateFeed.ReadAsync(Current, token), token); }
                catch (OperationCanceledException) { error = "连接 GitHub 超时，请稍后重试。"; }
                catch (InvalidDataException ex) { error = ex.Message; }
                catch (HttpRequestException) { error = "无法连接 GitHub，请检查网络后重试。"; }
                catch (Exception) { error = "无法读取版本信息，请稍后重试。"; }
                finally { checking = null; }
            }
            if (!IsDisposed && Visible) ShowResult(feed, error);
        }

        void ShowResult(UpdateFeed feed, string error)
        {
            if (error != null)
            {
                status.Text = "检查更新失败";
                status.ForeColor = Art.Text;
                detail.Text = error;
                action.Text = "重新检查";
                action.Visible = true;
            }
            else if (feed.Latest <= Current)
            {
                status.Text = "暂无可用更新";
                detail.Text = "GitHub 最新正式版为 " + feed.Latest + "。";
            }
            else
            {
                bool required = feed.RequiredSince != null;
                status.Text = (required ? "必要更新" : "可选更新") + "   ·   " + feed.Latest;
                if (required) status.ForeColor = Color.FromArgb(255, 189, 112);
                detail.Text = required
                    ? feed.RequiredSince + " 包含重大问题修复，建议尽快升级到最新版。"
                    : "新版提供新功能或常规改进，可按需升级。";
                releasePage = feed.ReleasePage;
                action.Text = "查看发布页";
                action.Visible = true;
            }
        }
    }
}
