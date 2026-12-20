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
        static Download active, resume;
        readonly bool automatic;
        protected override bool ShowWithoutActivation { get { return automatic; } }
        readonly float scale;
        readonly Label status, detail, message;
        readonly ActionButton action, patchButton;
        readonly CheckBox autoCheck, autoDownload;
        readonly ProgressBar bar;
        readonly System.Windows.Forms.Timer refresh;
        CancellationTokenSource checking;
        UpdateFeed result;
        Download transfer;
        string downloaded;

        // The centre and editor use different windows. A transfer must outlive
        // either dialog, with no callbacks into a disposed form.
        sealed class Download : IProgress<int>
        {
            internal readonly UpdateFeed Feed;
            internal readonly CancellationTokenSource Cancel = new CancellationTokenSource();
            internal readonly Task<string> Work;
            internal volatile int Percent;
            public void Report(int value) { Percent = Math.Max(0, Math.Min(100, value)); }

            internal Download(UpdateFeed feed)
            {
                Feed = feed;
                Work = Task.Run(() => feed.Patch.DownloadAsync(Program.Home, this, Cancel.Token,
                    beforeWrite: () => DiskSpace.Require(Program.Home)));
            }
        }

        internal sealed class PatchHint : Label
        {
            const string Info = "增量补丁只更新有改动的文件。支持当前版本时，可直接跨版本升级。\n" +
                "自动下载后仍需手动安装。没有匹配的补丁时，请查看发布页的升级说明。";
            readonly ToolTip tip = new ToolTip { InitialDelay = 250, AutoPopDelay = 12000, ShowAlways = true };

            internal PatchHint(float scale)
            {
                Text = "什么是增量补丁？";
                AccessibleName = Text;
                AccessibleDescription = Info;
                ForeColor = Art.Subtle;
                Font = new Font("Microsoft YaHei UI", 13 * scale, GraphicsUnit.Pixel);
                TextAlign = ContentAlignment.MiddleCenter;
                Cursor = Cursors.Help;
                SetStyle(ControlStyles.Selectable, true);
                TabStop = true;
                TabIndex = 1000;
                tip.SetToolTip(this, Info);
            }
            protected override void OnGotFocus(EventArgs e)
            {
                base.OnGotFocus(e);
                if (ShowFocusCues) tip.Show(Info, this, 0, Height, 12000);
                Invalidate();
            }
            protected override void OnLostFocus(EventArgs e)
            {
                tip.Hide(this);
                base.OnLostFocus(e);
                Invalidate();
            }
            protected override void OnPaint(PaintEventArgs e)
            {
                base.OnPaint(e);
                if (Focused && ShowFocusCues) ControlPaint.DrawFocusRectangle(e.Graphics, ClientRectangle);
            }
            protected override void Dispose(bool disposing)
            {
                if (disposing) tip.Dispose();
                base.Dispose(disposing);
            }
        }

        public static void Check(IWin32Window owner, float scale)
        {
            using (var dialog = new UpdateDialog(scale)) dialog.ShowDialog(owner);
        }

        internal static void ChannelChanged(bool beta)
        {
            // A later editor window must not reuse the previous channel's startup result.
            startup = null;
            notified = false;
            if (beta) return;
            if (active != null && active.Feed.IsPrerelease && !active.Work.IsCompleted)
                active.Cancel.Cancel();
            if (resume != null && resume.Feed.IsPrerelease) resume = null;
            for (int i = Application.OpenForms.Count - 1; i >= 0; --i)
            {
                var dialog = Application.OpenForms[i] as UpdateDialog;
                if (dialog != null && dialog.automatic && dialog.result != null && dialog.result.IsPrerelease)
                    dialog.Close();
            }
        }

        static bool Allowed(UpdateFeed feed)
        {
            return !feed.IsPrerelease || Settings.Load().participateInBeta;
        }

        static bool EnabledAtLaunch(Form owner)
        {
            var settings = Settings.Load();
            if (!settings.NeedsUpdateChoice() || asked) return settings.autoCheckUpdates == true;
            asked = true;
            using (var gate = new Mutex(false, @"Local\S3Studio2UpdateChoice"))
            {
                try { if (!gate.WaitOne(0)) return false; }
                catch (AbandonedMutexException) { }
                try
                {
                    string version = Settings.Version();
                    settings = Settings.Load();
                    if (!settings.NeedsUpdateChoice()) return settings.autoCheckUpdates == true;
                    float scale;
                    using (var g = owner.CreateGraphics()) scale = g.DpiX / 96f;
                    using (var prompt = new UpdateDialog(scale, choices: settings))
                    {
                        if (prompt.ShowDialog(owner) != DialogResult.OK) return settings.autoCheckUpdates == true;
                        try { Settings.RememberUpdates(prompt.autoCheck.Checked, version, prompt.autoDownload.Checked); }
                        catch (Exception)
                        {
                            MessageBox.Show(owner, "更新偏好未保存。可在首选项中重新设置。", Program.Product,
                                            MessageBoxButtons.OK, MessageBoxIcon.Warning);
                            return false;
                        }
                        return prompt.autoCheck.Checked;
                    }
                }
                finally { gate.ReleaseMutex(); }
            }
        }

        public static async void OnStartup(object sender, EventArgs args)
        {
            var owner = (Form)sender;
            try
            {
                if (startup == null)
                {
                    bool enabled = EnabledAtLaunch(owner);
                    bool beta = Settings.Load().participateInBeta;
                    startup = Task.Run(async () => {
                        using (var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(15)))
                            return await UpdateFeed.CheckStartupAsync(enabled, Program.Home, Current, timeout.Token,
                                beforeWrite: () => DiskSpace.Require(Program.Home), includePrereleases: beta);
                    });
                }
                // A foreground check may have started a download before opening the editor.
                var feed = resume != null ? resume.Feed : await startup;
                if (feed == null || owner.IsDisposed || !owner.Visible) return;
                while (!owner.Enabled && !owner.IsDisposed && owner.Visible) await Task.Delay(200);
                if (owner.IsDisposed || !owner.Visible || notified) return;
                var settings = Settings.Load();
                if (feed.IsPrerelease && !settings.participateInBeta) return;
                if (resume == null && (settings.autoCheckUpdates != true ||
                    feed.IncludesPrereleases != settings.participateInBeta)) return;
                notified = true;
                using (var g = owner.CreateGraphics())
                {
                    var dialog = new UpdateDialog(g.DpiX / 96f, feed);
                    dialog.Show(owner);
                }
            }
            catch (Exception) { /* A manual check reports connection errors. */ }
        }

        UpdateDialog(float scale, UpdateFeed available = null, Settings choices = null)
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
            ClientSize = new Size(P(508), P(310));
            Caption(Program.Product, 83, 20, 20, Art.Text, true).Width = P(255);
            Caption("当前版本  " + Current, 84, 49, 13, Art.Subtle).Width = P(254);
            Controls.Add(new PatchHint(scale) { Bounds = new Rectangle(P(344), P(32), P(142), P(32)) });
            if (choices != null)
            {
                Text = Program.Product + "   ·   软件更新";
                autoCheck = Option("启动时自动检查更新", 98, choices.autoCheckUpdates == true);
                Caption("从 GitHub 检查更新，成功后 24 小时内不再自动检查。", 47, 126, 13, Art.Subtle);
                autoDownload = Option("自动下载增量补丁", 164, choices.autoDownloadPatches == true);
                Caption("检查到匹配的补丁时在后台下载并校验，安装由你决定。", 47, 192, 13, Art.Subtle);
                var later = ButtonAt("以后再说", 220, 116);
                later.DialogResult = DialogResult.Cancel;
                CancelButton = later;
                var save = ButtonAt("保存设置", 343, 143);
                save.Primary = true;
                save.DialogResult = DialogResult.OK;
                AcceptButton = save;
                return;
            }
            status = Caption("正在检查更新…", 25, 96, 19, Art.Blue, true);
            detail = Caption("正在从 GitHub 获取版本信息。", 26, 127, 14, Art.Subtle);
            message = Caption("补丁需手动安装。", 26, 162, 14, Art.Text);
            bar = new ProgressBar { Bounds = new Rectangle(P(26), P(202), P(456), P(8)), Visible = false };
            Controls.Add(bar);
            refresh = new System.Windows.Forms.Timer { Interval = 120 };
            refresh.Tick += delegate { ShowProgress(); };
            var close = ButtonAt("关闭", 22, 92);
            close.DialogResult = DialogResult.Cancel;
            if (automatic) close.Click += delegate { Close(); };
            CancelButton = close;
            action = ButtonAt("查看发布页", 202, 128);
            action.Visible = false;
            action.Click += delegate {
                if (result == null) StartCheck();
                else
                {
                    try { Process.Start(new ProcessStartInfo(result.ReleasePage) { UseShellExecute = true }); }
                    catch (System.ComponentModel.Win32Exception)
                    {
                        MessageBox.Show(this, "无法打开浏览器。可手动访问以下地址。\n" + result.ReleasePage,
                            Text, MessageBoxButtons.OK, MessageBoxIcon.Information);
                    }
                }
            };
            patchButton = ButtonAt("下载增量补丁", 336, 150);
            patchButton.Primary = true;
            patchButton.Visible = false;
            patchButton.Click += delegate {
                if (transfer != null && !transfer.Work.IsCompleted) transfer.Cancel.Cancel();
                else if (downloaded != null) Locate();
                else BeginDownload();
            };
            Shown += delegate {
                if (automatic) ShowResult(available, null);
                else if (active != null && !active.Work.IsCompleted && Allowed(active.Feed)) ShowResult(active.Feed, null);
                else StartCheck();
            };
            FormClosing += (s, e) => {
                if (transfer != null && !transfer.Work.IsCompleted && !transfer.Cancel.IsCancellationRequested
                    && Allowed(transfer.Feed)) resume = transfer;
                if (e.CloseReason == CloseReason.FormOwnerClosing || resume != null) notified = false;
            };
            Disposed += delegate {
                refresh.Dispose();
                if (checking != null) checking.Cancel();
            };
        }

        CheckBox Option(string text, int y, bool selected)
        {
            var box = new CheckBox { Text = text, Bounds = new Rectangle(P(27), P(y), P(450), P(28)),
                ForeColor = Art.Text, BackColor = Art.Canvas, Checked = selected,
                Font = new Font("Microsoft YaHei UI", 16 * scale, FontStyle.Bold, GraphicsUnit.Pixel) };
            Controls.Add(box);
            return box;
        }

        int P(int n) { return (int)Math.Round(n * scale); }

        Label Caption(string text, int x, int y, int size, Color ink, bool bold = false)
        {
            var label = new Label { Text = text, Bounds = new Rectangle(P(x), P(y), P(486-x), P(29)),
                TextAlign = ContentAlignment.MiddleLeft, ForeColor = ink, AutoEllipsis = true,
                Font = new Font("Microsoft YaHei UI", size * scale, bold ? FontStyle.Bold : FontStyle.Regular,
                                GraphicsUnit.Pixel) };
            Controls.Add(label);
            return label;
        }

        ActionButton ButtonAt(string text, int x, int width, int y = 244)
        {
            var button = new ActionButton { Text = text, ScaleUnit = scale, BackColor = Art.Canvas,
                Bounds = new Rectangle(P(x), P(y), P(width), P(44)) };
            Controls.Add(button);
            return button;
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            Art.Prepare(e.Graphics, scale);
            Art.Brand(e.Graphics, 28, 25);
            using (var line = new Pen(Art.Border, 1 / scale)) e.Graphics.DrawLine(line, 28, 86, 481, 86);
        }

        async void StartCheck()
        {
            if (checking != null) return;
            action.Visible = false;
            status.Text = "正在检查更新…";
            status.ForeColor = Art.Blue;
            bool beta = Settings.Load().participateInBeta;
            detail.Text = beta ? "正在从 GitHub 获取正式版和预发布版信息。" : "正在从 GitHub 获取正式版信息。";
            UpdateFeed feed = null;
            string error = null;
            using (checking = new CancellationTokenSource(TimeSpan.FromSeconds(15)))
            {
                var token = checking.Token;
                try { feed = await Task.Run(() => UpdateFeed.ReadAsync(Current, token, includePrereleases: beta), token); }
                catch (OperationCanceledException) { error = "连接 GitHub 超时，请稍后重试。"; }
                catch (InvalidDataException ex) { error = ex.Message; }
                catch (HttpRequestException) { error = "无法连接 GitHub，请检查网络后重试。"; }
                catch (Exception) { error = "无法读取版本信息，请稍后重试。"; }
                finally { checking = null; }
            }
            if (IsDisposed || !Visible) return;
            if (feed != null && beta != Settings.Load().participateInBeta)
            {
                StartCheck();
                return;
            }
            ShowResult(feed, error);
        }

        void ShowResult(UpdateFeed feed, string error)
        {
            if (feed != null && !Allowed(feed))
            {
                feed = null;
                error = "已退出 beta 测试，请重新检查正式版。";
            }
            result = feed;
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
                detail.Text = "GitHub 最新" + (feed.IsPrerelease ? "预发布版" : "正式版") +
                    "为 " + feed.Latest + (feed.Latest < Current ? "，无需降级。" : "。");
                message.Text = "";
            }
            else
            {
                bool required = feed.RequiredSince != null;
                status.Text = (feed.IsPrerelease ? "预发布版 · Beta" : required ? "必要更新" : "可选更新") +
                    "   ·   " + feed.Latest;
                if (required) status.ForeColor = Color.FromArgb(255, 189, 112);
                detail.Text = required
                    ? feed.RequiredSince + " 包含重大问题修复，建议尽快升级到最新版。"
                    : "新版提供新功能或常规改进，可按需升级。";
                if (feed.IsPrerelease)
                    detail.Text = required ? "正式版 " + feed.RequiredSince + " 包含必要修复。此预发布版可选。"
                                           : "已参与 beta 测试。预发布版可能不稳定，可按需安装。";
                action.Text = "查看发布页";
                action.Visible = true;
                if (feed.Patch == null)
                {
                    message.Text = "没有匹配当前版本的增量补丁。请查看发布页的升级说明。";
                    return;
                }
                patchButton.Visible = true;
                message.Text = "增量补丁  " + PatchSize() + "  ·  需手动安装";
                if (active != null && active.Feed == feed) Watch(active);
                else if (Settings.Load().autoDownloadPatches == true) BeginDownload();
            }
        }

        string PatchSize()
        {
            long bytes = result.Patch.Size;
            return bytes >= 1048576 ? (bytes / 1048576.0).ToString("0.0") + " MiB"
                : Math.Ceiling(bytes / 1024.0) + " KiB";
        }

        void BeginDownload()
        {
            if (!Allowed(result))
            {
                message.Text = "已退出 beta 测试，请重新检查正式版。";
                patchButton.Visible = false;
                return;
            }
            if (active != null && !active.Work.IsCompleted && active.Feed.Patch.Name != result.Patch.Name)
            {
                message.Text = "另一个补丁正在下载，请稍后重试。";
                return;
            }
            if (active == null || active.Work.IsCompleted) active = new Download(result);
            Watch(active);
        }

        void ShowProgress()
        {
            bar.Value = transfer.Percent;
            message.Text = transfer.Cancel.IsCancellationRequested ? "正在取消下载…" :
                "正在下载增量补丁  " + bar.Value + "%  ·  " + PatchSize() + "  ·  关闭窗口后继续下载";
        }

        async void Watch(Download download)
        {
            resume = null;
            transfer = download;
            patchButton.Text = "取消下载";
            bar.Visible = true;
            ShowProgress();
            refresh.Start();
            string error = null;
            try { downloaded = await download.Work; }
            catch (OperationCanceledException)
            {
                error = download.Cancel.IsCancellationRequested ? "已取消下载。" : "下载超时，请重试。";
            }
            catch (InvalidDataException e) { error = e.Message; }
            catch (DiskSpaceException) { error = "磁盘空间不足，请释放空间或调整首选项中的红线。"; }
            catch (UnauthorizedAccessException) { error = "无法写入更新目录，请检查文件夹权限。"; }
            catch (Exception) { error = "下载失败，请检查网络后重试，或从发布页下载。"; }
            if (IsDisposed || Disposing || transfer != download) return;
            refresh.Stop();
            bar.Visible = false;
            message.Text = error ?? "补丁已下载并通过校验。请退出 S3 Studio 后手动运行补丁。";
            patchButton.Text = error == null ? "在文件夹中显示" : "重试下载";
        }

        void Locate()
        {
            if (!File.Exists(downloaded))
            {
                downloaded = null;
                message.Text = "找不到已下载的补丁，请重新下载。";
                patchButton.Text = "重新下载";
                return;
            }
            try
            {
                Process.Start(new ProcessStartInfo(Path.Combine(Environment.GetFolderPath(
                    Environment.SpecialFolder.Windows), "explorer.exe"), "/select,\"" + downloaded + "\"")
                    { UseShellExecute = false });
            }
            catch (System.ComponentModel.Win32Exception)
            {
                MessageBox.Show(this, "无法打开文件夹。文件保存在\n" + downloaded,
                    Text, MessageBoxButtons.OK, MessageBoxIcon.Information);
            }
        }
    }
}
