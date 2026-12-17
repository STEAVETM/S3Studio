using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Security.Cryptography;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

namespace S3Studio
{
    internal sealed class Workbench : Form
    {
        readonly Request request;
        readonly Engine engine;
        readonly Timer monitor = new Timer { Interval = 300 };
        readonly Label notice;
        WebView2 view;
        bool closing, allowClose, connected, checking;
        public string Error { get; private set; }
        string clipboard;
        protected override bool ShowWithoutActivation { get { return request != null && request.Smoke; } }

        public Workbench(Request request)
        {
            this.request = request;
            engine = new Engine(request);
            Program.Theme(this);
            Text = request.Library ? "素材库   —   " + Program.Product : Program.Product;
            BackColor = Color.FromArgb(18, 22, 29);
            AutoScaleMode = AutoScaleMode.None;
            StartPosition = FormStartPosition.CenterScreen;
            MinimumSize = new Size(1024, 600);
            ClientSize = new Size(1366, 768);
            if (request.Smoke)
            {
                StartPosition = FormStartPosition.Manual;
                Location = new Point(-32000, -32000);
                Opacity = 0;
                ShowInTaskbar = false;
            }
            else WindowState = FormWindowState.Maximized;
            notice = new Label {
                Dock = DockStyle.Fill, TextAlign = ContentAlignment.MiddleCenter,
                ForeColor = Color.FromArgb(180, 205, 244), Font = new Font("Microsoft YaHei UI", 12),
                Text = request.Library ? "正在打开素材库…" :
                       request.Legacy != null ? "正在复制旧版素材库和工程配乐…" :
                       request.Create ? "正在创建工程…" : "正在打开工程…"
            };
            Controls.Add(notice);
            monitor.Tick += delegate {
                if (!closing && !engine.Running)
                {
                    if (request.Library) Fail("素材库服务已退出，请重新打开。");
                    else if (connected) Finish();
                    else Fail("剪辑引擎在完成工作台绑定之前已退出。");
                }
            };
        }

        protected override void OnLoad(EventArgs e)
        {
            base.OnLoad(e);
            BeginInvoke(new Action(Connect));
        }

        async void Connect()
        {
            try
            {
                await engine.StartAsync();
                if (closing) return;
                monitor.Start();
                if (!request.Library) Text = engine.Info.name + "   —   " + Program.Product;
                notice.Text = request.Library ? "正在加载素材库…" : "正在加载剪辑工作台…";
                await CreateBrowser();
                if (closing) return;
                var core = view.CoreWebView2;
                core.Navigate(engine.Info.url);
                var wait = Stopwatch.StartNew();
                while (!closing && wait.Elapsed < TimeSpan.FromSeconds(60))
                {
                    await Task.Delay(120);
                    if (closing || !engine.SameOrigin(core.Source)) continue;
                    string probe = request.Library
                        ? "window.s3LibraryReady===true && typeof window.s3LibraryBusy==='function'"
                        : "document.documentElement.dataset.desktopReady==='1' && !!document.querySelector('main')";
                    if (await core.ExecuteScriptAsync(probe) != "true") continue;
                    if (closing || !engine.SameOrigin(core.Source)) return;
                    if (request.Library && request.Smoke &&
                        await core.ExecuteScriptAsync("window.s3LibraryBusy()") != "false") continue;
                    if (closing) return;
                    connected = true;
                    if (!request.Library) core.PostWebMessageAsString("preview:sync");
                    notice.Visible = false;
                    if (!request.Smoke)
                    {
                        if (!request.Library) Recent.Update(engine.Info.path, engine.Info.name);
                        view.Focus();
                    }
                    else if (request.Library) Finish();
                    else
                    {
                        await CheckCopySupport(core);
                        if (!closing) WriteReport();
                    }
                    return;
                }
                if (!closing) Fail(request.Library ? "未能加载素材库，请关闭后重试。" :
                    "工作台未能完成工程绑定，请关闭后重试。");
            }
            catch (Exception ex)
            {
                if (!closing)
                    Fail(ex.Message.Contains("://") ? "无法打开本地工作台。" : ex.Message);
            }
        }

        async Task CreateBrowser()
        {
            string data = Path.Combine(Program.Home, "WebView2", request.Smoke ? "Smoke" : "Desktop");
            string flags = "--autoplay-policy=no-user-gesture-required";
            if (request.Smoke)
                flags += " --mute-audio --disable-background-timer-throttling --disable-renderer-backgrounding --disable-backgrounding-occluded-windows";
            var options = new CoreWebView2EnvironmentOptions { AdditionalBrowserArguments = flags };
            var env = await CoreWebView2Environment.CreateAsync(null, data, options);
            if (closing) return;
            var controller = env.CreateCoreWebView2ControllerOptions();
            // Cookies are not scoped by port. Give each project a separate,
            // private browser profile even though all engines use 127.0.0.1.
            var identity = request.Library ? "Library-" + engine.Origin : request.Project.ToUpperInvariant();
            using (var sha = SHA256.Create())
                controller.ProfileName = "Studio-" + BitConverter.ToString(
                    sha.ComputeHash(Encoding.UTF8.GetBytes(identity)), 0, 12).Replace("-", "");
            controller.IsInPrivateModeEnabled = true;
            view = new WebView2 { Dock = DockStyle.Fill, DefaultBackgroundColor = BackColor };
            Controls.Add(view);
            await view.EnsureCoreWebView2Async(env, controller);
            if (closing) return;
            view.AllowExternalDrop = false;
            var core = view.CoreWebView2;
            if (request.Smoke)
            {
                core.IsMuted = true;
                if (!core.IsMuted) throw new InvalidOperationException("自动测试无法静音，已停止加载。");
            }
            var settings = core.Settings;
            settings.AreDevToolsEnabled = false;
            settings.AreDefaultContextMenusEnabled = false;
            settings.AreBrowserAcceleratorKeysEnabled = false;
            settings.AreHostObjectsAllowed = false;
            settings.IsPasswordAutosaveEnabled = false;
            settings.IsGeneralAutofillEnabled = false;
            settings.IsStatusBarEnabled = false;
            settings.IsZoomControlEnabled = false;
            settings.IsWebMessageEnabled = true;
            core.NavigationStarting += (s, e) => { if (!engine.SameOrigin(e.Uri)) e.Cancel = true; };
            core.FrameNavigationStarting += (s, e) => { e.Cancel = true; };
            core.NewWindowRequested += (s, e) => { e.Handled = true; };
            core.DownloadStarting += (s, e) => { e.Cancel = true; };
            // WebView2 prompts for ClipboardRead. User-initiated writes on
            // loopback are available without granting that permission.
            core.PermissionRequested += (s, e) => { e.State = CoreWebView2PermissionState.Deny; };
            core.WebMessageReceived += MessageFromWorkbench;
            core.ProcessFailed += (s, e) => {
                if (!closing && (e.ProcessFailedKind == CoreWebView2ProcessFailedKind.BrowserProcessExited ||
                                 e.ProcessFailedKind == CoreWebView2ProcessFailedKind.RenderProcessExited))
                    BeginInvoke(new Action(() => Fail(request.Library ? "素材库显示进程已退出，请重新打开。" :
                        "工作台显示进程已退出，请重新打开工程。")));
            };
            core.NavigationCompleted += (s, e) => {
                if (!e.IsSuccess && !closing && !connected &&
                    e.WebErrorStatus != CoreWebView2WebErrorStatus.OperationCanceled)
                    BeginInvoke(new Action(() => Fail(request.Library ? "未能载入素材库，请重新打开。" :
                        "未能载入本地工作台，请重新打开工程。")));
            };
            Resize += (s, e) => Fit();
            Fit();
        }

        void Fit()
        {
            if (view == null || closing || WindowState == FormWindowState.Minimized) return;
            using (Graphics g = CreateGraphics())
            {
                var zoom = 96.0 / g.DpiX * Math.Min(ClientSize.Width / 1152.0, ClientSize.Height / 640.0);
                zoom = Math.Max(.4, Math.Min(1.0, zoom));
                if (Math.Abs(zoom - view.ZoomFactor) > .002) view.ZoomFactor = zoom;
            }
        }

        async Task CheckCopySupport(CoreWebView2 core)
        {
            // Test capabilities only. Never read or replace the OS clipboard.
            await core.ExecuteScriptAsync(
                "window.__s3CopyProbe='pending';" +
                "if(!isSecureContext||!navigator.clipboard?.writeText||!document.queryCommandSupported('copy'))" +
                "window.__s3CopyProbe='unsupported';else navigator.permissions.query({name:'clipboard-write'})" +
                ".then(s=>window.__s3CopyProbe=s.state).catch(()=>window.__s3CopyProbe='unknown')");
            for (int i = 0; i < 10 && !closing && engine.SameOrigin(core.Source); i++)
            {
                await Task.Delay(50);
                if (closing) return;
                clipboard = (await core.ExecuteScriptAsync("window.__s3CopyProbe")).Trim('"');
                if (clipboard != "pending") break;
            }
        }

        void WriteReport()
        {
            var r = engine.Info;
            // Explicit smoke mode only. The test runner owns this temporary
            // handoff outside the project, and must remove it after shutdown.
            Program.Write(request.Report, new {
                ok = true, desktopReady = true, muted = view.CoreWebView2.IsMuted, r.instanceId, r.projectId, r.name, r.path,
                pid = Process.GetCurrentProcess().Id, enginePid = engine.Pid,
                runtime = Program.Runtime, clipboardWrite = clipboard, origin = engine.Origin,
                r.shutdownUrl, r.shutdownKey, r.uiKey
            }, false);
        }

        // The project engine has already opened a validated local folder.
        // This bridge only foregrounds an existing Explorer at that exact path.
        // It never launches a path or accepts a window handle from web content.
        [DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr hwnd);
        [DllImport("user32.dll")] static extern bool IsIconic(IntPtr hwnd);
        [DllImport("user32.dll")] static extern bool ShowWindowAsync(IntPtr hwnd, int cmd);
        [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
        [DllImport("user32.dll", CharSet=CharSet.Unicode)]
        static extern int GetClassName(IntPtr hwnd, StringBuilder name, int limit);

        static void ReleaseShell(object item)
        {
            if (item != null && Marshal.IsComObject(item)) Marshal.ReleaseComObject(item);
        }

        internal static IntPtr FindExplorer(string path)
        {
            object shell = null, windows = null;
            try
            {
                shell = Activator.CreateInstance(Type.GetTypeFromProgID("Shell.Application", true));
                windows = ((dynamic)shell).Windows();
                int count = ((dynamic)windows).Count;
                for (int i = 0; i < count; i++)
                {
                    object item = null;
                    try
                    {
                        item = ((dynamic)windows).Item(i);
                        if (item == null) continue;
                        dynamic tab = item;
                        Uri location;
                        if (!Uri.TryCreate((string)tab.LocationURL, UriKind.Absolute, out location)
                            || !location.IsFile || !String.Equals(location.LocalPath.TrimEnd('\\'), path.TrimEnd('\\'),
                                StringComparison.OrdinalIgnoreCase)) continue;
                        var hwnd = new IntPtr((int)tab.HWND);
                        var name = new StringBuilder(64);
                        if (GetClassName(hwnd, name, name.Capacity) > 0 && name.ToString() == "CabinetWClass")
                            return hwnd;
                    }
                    catch (Exception) { } // A tab can close during enumeration.
                    finally { ReleaseShell(item); }
                }
            }
            finally { ReleaseShell(windows); ReleaseShell(shell); }
            return IntPtr.Zero;
        }

        int focusRequest;
        async void FocusExport(string path)
        {
            int ticket = ++focusRequest;
            try
            {
                // Explorer may reuse a minimized window or finish navigation later.
                // Keep shell enumeration off the editor's rendering thread.
                for (int i = 0; i < 12; i++)
                {
                    IntPtr hwnd = await Task.Run(() => FindExplorer(path));
                    if (closing || IsDisposed || ticket != focusRequest) return;
                    if (hwnd != IntPtr.Zero)
                    {
                        if (IsIconic(hwnd)) ShowWindowAsync(hwnd, 9);
                        if (GetForegroundWindow() == hwnd || SetForegroundWindow(hwnd)) return;
                    }
                    await Task.Delay(100);
                    if (closing || IsDisposed || ticket != focusRequest || (!ContainsFocus && GetForegroundWindow() != Handle)) return;
                }
            }
            catch (Exception) { } // Folder opening works even without Shell automation.
        }

        // Some input methods consume Ctrl+Space before WebView2's DOM sees it.
        // Reserve it only while this editor is in front and accepts shortcuts.
        const int PreviewId = 0x5325;
        const int WmHotkey = 0x0312;
        const uint ControlNoRepeat = 0x4002;
        bool wantsPreview, ownsPreview;

        [DllImport("user32.dll", SetLastError = true)]
        static extern bool RegisterHotKey(IntPtr window, int id, uint modifiers, uint key);
        [DllImport("user32.dll")]
        static extern bool UnregisterHotKey(IntPtr window, int id);

        void SyncPreviewShortcut(bool active)
        {
            if (!IsHandleCreated) return;
            bool reserve = active && wantsPreview && !closing && connected && !request.Library &&
                           !request.Smoke && GetForegroundWindow() == Handle;
            if (!reserve && ownsPreview)
            {
                UnregisterHotKey(Handle, PreviewId);
                ownsPreview = false;
            }
            else if (reserve && !ownsPreview)
            {
                ownsPreview = RegisterHotKey(Handle, PreviewId, ControlNoRepeat, (uint)Keys.Space);
                // If another program has reserved the chord, leave its binding alone.
                if (!ownsPreview) view.CoreWebView2.PostWebMessageAsString("preview:unavailable");
            }
        }

        protected override void OnActivated(EventArgs e)
        {
            base.OnActivated(e);
            SyncPreviewShortcut(true);
        }

        protected override void OnDeactivate(EventArgs e)
        {
            SyncPreviewShortcut(false);
            base.OnDeactivate(e);
        }

        protected override void OnHandleDestroyed(EventArgs e)
        {
            SyncPreviewShortcut(false);
            ownsPreview = false;
            base.OnHandleDestroyed(e);
        }

        protected override void WndProc(ref Message m)
        {
            if (m.Msg == WmHotkey && m.WParam.ToInt32() == PreviewId)
            {
                if (ownsPreview && !closing && connected && GetForegroundWindow() == Handle &&
                    view.CoreWebView2 != null && engine.SameOrigin(view.CoreWebView2.Source))
                    view.CoreWebView2.PostWebMessageAsString("preview:run");
                return;
            }
            base.WndProc(ref m);
        }

        void MessageFromWorkbench(object sender, CoreWebView2WebMessageReceivedEventArgs e)
        {
            if (closing || !connected || !engine.SameOrigin(e.Source) ||
                !engine.SameOrigin(view.CoreWebView2.Source)) return;
            string command;
            try { command = e.TryGetWebMessageAsString(); }
            catch (ArgumentException) { return; }
            if (command == "preview:on" || command == "preview:off")
            {
                wantsPreview = command == "preview:on";
                SyncPreviewShortcut(true);
                return;
            }
            if (command != null && command.StartsWith("focusExport:", StringComparison.Ordinal))
            {
                FocusExport(command.Substring("focusExport:".Length));
                return;
            }
            if (command == "quit") BeginInvoke(new Action(Close));
            if (command == "preferences") BeginInvoke(new Action(async delegate {
                if (closing || !Preferences.Edit(this) || closing || IsDisposed) return;
                try {
                    if (engine.SameOrigin(view.CoreWebView2.Source))
                        await view.CoreWebView2.ExecuteScriptAsync("window.dispatchEvent(new Event('s3preferences'))");
                } catch (InvalidOperationException) { }
            }));
            if (command == "projectCenter" && !request.Smoke)
            {
                try
                {
                    Process.Start(new ProcessStartInfo(Application.ExecutablePath) {
                        UseShellExecute = false, WorkingDirectory = Program.Root }).Dispose();
                }
                catch (Exception)
                {
                    MessageBox.Show(this, "无法打开新窗口，请检查安装位置。", Program.Product);
                }
            }
        }

        async Task<bool> CanClose()
        {
            if (request.Smoke || !connected || !engine.Running || !engine.SameOrigin(view.CoreWebView2.Source))
                return true;
            const string state = "(()=>{if(typeof db==='undefined')return 0;" +
                "if(window.sharedExport?.busy())return 3;" +
                "if(db.render?.status==='running')return 2;" +
                "return window.desktop?.dirty?.()||db.jobs?.some(j=>['录制中','识别中','排队','校准中','等封装'].includes(j.status))?1:0})()";
            var script = view.CoreWebView2.ExecuteScriptAsync(request.Library ? "window.s3LibraryBusy()" : state);
            if (await Task.WhenAny(script, Task.Delay(1500)) != script)
                return Confirm(request.Library ? "素材库暂时没有响应。关闭窗口将取消进行中的导出，仍要关闭吗？" :
                    "工作台暂时没有响应，仍要关闭工程吗？");
            string result = await script;
            if (request.Library)
                return result == "false" || Confirm("关闭素材库将取消进行中的导出和其他操作，未保存的修改会丢失。\n\n仍要关闭吗？");
            if (result == "3")
                return Confirm("素材库正在导出。关闭工程会取消本次导出，保留已完成的文件。\n\n仍要关闭吗？");
            if (result == "2")
            {
                MessageBox.Show(this, "正在导出成片，请先取消渲染或等待完成。", Program.Product,
                                MessageBoxButtons.OK, MessageBoxIcon.Information);
                return false;
            }
            return result == "0" || Confirm("关闭工程会丢弃尚未提交的输入，并停止当前分析。已写入的标记会保留，OBS 录制不受影响。\n\n继续关闭吗？");
        }

        bool Confirm(string message)
        {
            return MessageBox.Show(this, message, Program.Product, MessageBoxButtons.YesNo,
                MessageBoxIcon.Question, MessageBoxDefaultButton.Button2) == DialogResult.Yes;
        }

        protected override void OnFormClosing(FormClosingEventArgs e)
        {
            if (!allowClose && e.CloseReason != CloseReason.WindowsShutDown)
            {
                e.Cancel = true;
                if (!checking && !closing)
                {
                    checking = true;
                    BeginInvoke(new Action(RequestClose));
                }
            }
            base.OnFormClosing(e);
        }

        async void RequestClose()
        {
            bool accepted;
            if (request.Library && connected) view.Enabled = false;
            try { accepted = await CanClose(); }
            catch { accepted = request.Smoke || closing || Confirm(request.Library ?
                "无法确认导出状态。关闭窗口将取消进行中的导出，仍要关闭吗？" : "无法确认工作台状态，仍要关闭工程吗？"); }
            checking = false;
            if (accepted && !closing) Finish();
            else if (request.Library && connected && !closing) { view.Enabled = true; view.Focus(); }
        }

        void Fail(string message)
        {
            if (closing) return;
            Error = message;
            Finish();
        }

        async void Finish()
        {
            if (closing) return;
            closing = true;
            SyncPreviewShortcut(false);
            monitor.Stop();
            notice.Text = request.Library ? "正在关闭素材库…" : "正在关闭工程…";
            notice.Visible = true;
            notice.BringToFront();
            try {
                await engine.StopAsync();
                if (request.Library && request.Smoke && connected && Error == null)
                {
                    if (!engine.LibraryStopped) throw new IOException("素材库服务未正常退出。");
                    Program.Write(request.Report, new {
                        ok=true, app="library", libraryReady=true, busy=false, engineExited=true,
                        pid=Process.GetCurrentProcess().Id, enginePid=engine.Pid, runtime=Program.Runtime
                    },false);
                }
            }
            catch (Exception ex) {
                Error = request.Library ? "关闭素材库时出错。"+ex.Message :
                    "引擎关闭时未返回确认，请稍后再打开该工程。";
            }
            allowClose = true;
            if (!IsDisposed) BeginInvoke(new Action(Close));
        }

        protected override void Dispose(bool disposing)
        {
            if (disposing)
            {
                closing = true;
                SyncPreviewShortcut(false);
                monitor.Dispose();
                engine.Dispose();
            }
            base.Dispose(disposing);
        }
    }
}
