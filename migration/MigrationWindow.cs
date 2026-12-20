using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Forms;

namespace S3Studio
{
    internal sealed class MigrationWindow : Form
    {
        static readonly string[] KeysByRow = { "app", "workspace", "sharedFolder", "sharedIndex" };
        static readonly string[] Names = { "应用程序", "项目目录", "素材库", "素材索引" };
        static readonly string[] FolderNames = { "S3Studio2", "工程", "素材库", "索引" };
        readonly TextBox[] paths = new TextBox[4];
        readonly string[] source;
        readonly List<Control> edits = new List<Control>();
        readonly Label status, detail;
        readonly ActionButton execute, close;
        readonly ProgressBar progress;
        readonly float scale;
        readonly ToolTip tips = new ToolTip();
        bool busy, done, recovery;
        string token;

        int P(int n) { return (int)Math.Round(n * scale); }

        Label Caption(string text, int x, int y, int w, int h, int size, Color color, bool bold = false)
        {
            var label = new Label { Text = text, UseMnemonic = false, ForeColor = color,
                Bounds = new Rectangle(P(x), P(y), P(w), P(h)), AutoEllipsis = true,
                TextAlign = ContentAlignment.MiddleLeft,
                Font = new Font("Microsoft YaHei UI", P(size), bold ? FontStyle.Bold : FontStyle.Regular, GraphicsUnit.Pixel) };
            Controls.Add(label);
            return label;
        }

        ActionButton ButtonAt(string text, int x, int y, int w, Action click)
        {
            var control = new ActionButton { Text = text, ScaleUnit = scale, BackColor = Art.Canvas,
                Bounds = new Rectangle(P(x), P(y), P(w), P(42)), AccessibleName = text };
            control.Click += delegate { click(); };
            Controls.Add(control);
            return control;
        }

        internal MigrationWindow()
        {
            Text = "S3 Studio   ·   迁移工具";
            Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
            BackColor = Art.Canvas;
            FormBorderStyle = FormBorderStyle.FixedDialog;
            AutoScaleMode = AutoScaleMode.None;
            MaximizeBox = false;
            StartPosition = FormStartPosition.CenterScreen;
            var bounds = Screen.FromPoint(Cursor.Position).WorkingArea;
            using (var g = Graphics.FromHwnd(IntPtr.Zero))
                scale = Math.Min(g.DpiX / 96f, Math.Min((bounds.Width - 36) / 802f, (bounds.Height - 72) / 602f));
            ClientSize = new Size(P(802), P(602));
            source = Launcher.Sources();
            Caption("迁移工具  ·  " + Launcher.Version, 26, 15, 255, 38, 23, Art.Text, true);
            Caption("只修改要迁移的位置。也可以统一选一个父目录，自动分成四个文件夹。", 27, 54, 742, 27, 14, Art.Subtle);
            edits.Add(ButtonAt("恢复当前路径", 484, 14, 136, () => SetAll(null)));
            edits.Add(ButtonAt("统一选择位置…", 625, 14, 151, () => Pick(-1)));
            for (int i = 0; i != paths.Length; i++)
            {
                int n = i, top = 94 + i * 77;
                Caption(Names[i], 28, top, 100, 38, 15, Art.Text, true);
                var field = new TextBox { Text = source[i], BackColor = Art.Panel, ForeColor = Art.Text,
                    Font = new Font("Microsoft YaHei UI", P(15), GraphicsUnit.Pixel),
                    AccessibleName = Names[i] + "的目标文件夹", BorderStyle = BorderStyle.FixedSingle,
                    Bounds = new Rectangle(P(132), P(top+6), P(544), P(30)) };
                paths[i] = field;
                Controls.Add(field);
                edits.Add(field);
                edits.Add(ButtonAt("浏览…", 684, top-2, 92, () => Pick(n)));
                var from = Caption("当前    " + source[i], 132, top+37, 632, 23, 12, Art.Subtle);
                tips.SetToolTip(from, source[i]);
                field.TextChanged += delegate { if (!busy && !done) ResetPreview(); };
            }
            progress = new ProgressBar { Bounds = new Rectangle(P(28), P(410), P(746), P(6)), Maximum = 100 };
            Controls.Add(progress);
            status = Caption("", 27, 429, 745, 30, 16, Art.Blue, true);
            detail = Caption("", 27, 461, 747, 63, 13, Art.Subtle);
            close = ButtonAt("关闭", 514, 539, 106, Close);
            execute = ButtonAt("检查迁移计划", 626, 539, 150, Start);
            execute.Primary = true;
            AcceptButton = execute;
            CancelButton = close;
            FormClosing += (s, e) => { if (busy) e.Cancel = true; };
            FormClosed += delegate { tips.Dispose(); };
            ResetPreview();
            CheckRecovery();
        }

        void SetAll(string path)
        {
            for (int i = 0; i < paths.Length; i++)
                paths[i].Text = path == null ? source[i] : Path.Combine(path, FolderNames[i]);
        }

        void Pick(int row)
        {
            using (var chooser = new FolderBrowserDialog {
                Description = row < 0 ? "选择父目录，程序会为各项创建独立子目录。" :
                              "为「" + Names[row] + "」选择一个空文件夹。",
                ShowNewFolderButton = true,
                SelectedPath = row < 0 ? "" : paths[row].Text })
            {
                if (chooser.ShowDialog(this) != DialogResult.OK) return;
                if (row < 0) SetAll(chooser.SelectedPath);
                else paths[row].Text = chooser.SelectedPath;
            }
        }

        void ResetPreview()
        {
            token = null;
            progress.Value = 0;
            execute.Text = "检查迁移计划";
            status.Text = "迁移前先检查目标位置和可用空间";
            detail.Text = "将复制所选目录中的全部文件并逐一校验，原目录保留。请选择独立的空文件夹。\n项目目录外的工程与外部原片不会搬动。迁移期间请勿编辑或录制。";
        }

        void CheckRecovery()
        {
            recovery = File.Exists(Path.Combine(Launcher.Home, "MigrationPending.json"));
            if (!recovery) return;
            foreach (var edit in edits) edit.Enabled = false;
            status.Text = "上次切换位置尚未完成";
            detail.Text = "请先恢复迁移前的设置和索引。复制出的文件将保留，恢复后再重新打开软件。";
            execute.Text = "恢复原配置";
        }

        static string SizeText(long size)
        {
            return size >= (1L << 30) ? (size / (double)(1L << 30)).ToString("0.00") + " GB"
                : (size / (double)(1L << 20)).ToString("0.##") + " MB";
        }

        async void Start()
        {
            if (busy || done) return;
            var targets = new Dictionary<string,string>();
            var original = new Dictionary<string,string>();
            for (int i = 0; i < paths.Length; i++)
            {
                targets[KeysByRow[i]] = paths[i].Text.Trim();
                original[KeysByRow[i]] = source[i];
            }
            bool applying = token != null;
            if (applying && MessageBox.Show(this, "确认按上方位置复制并切换？\n\n会更新所选目录内的路径引用，并同步当前项目目录下的工程与素材索引。原目录保留，迁移期间请勿断开磁盘。",
                    "确认迁移", MessageBoxButtons.YesNo, MessageBoxIcon.Question,
                    MessageBoxDefaultButton.Button2) != DialogResult.Yes) return;
            busy = true;
            execute.Enabled = close.Enabled = false;
            foreach (var edit in edits) edit.Enabled = false;
            status.Text = recovery ? "正在恢复原配置…" : applying ? "正在核对迁移计划…" : "正在检查存储位置…";
            detail.Text = "正在核对本机文件，请勿关闭应用或修改相关文件。";
            try
            {
                var json = new JavaScriptSerializer();
                string input = json.Serialize(new { target=targets, current=original, token=token, recover=recovery,
                    installed=Launcher.Root, version=Launcher.Version });
                var result = await Task.Run(() => InvokeWorker(input));
                if (applying || recovery)
                {
                    done = true;
                    execute.Visible = false;
                    AcceptButton = close;
                    status.Text = recovery ? "原配置已恢复" : "迁移完成，已切换至新位置";
                    detail.Text = "备份目录    " + result["backup"] +
                        (recovery ? "\n请重新打开软件。" : "\n请从开始菜单重新打开。若已接入 MCP，请同步检查客户端的路径配置。");
                    progress.Value = 100;
                }
                else
                {
                    token = (string)result["token"];
                    var sizes = (Dictionary<string,object>)result["sizes"];
                    status.Text = String.Format("将复制 {0:N0} 个文件，共 {1}   ·   检查到 {2} 个工程",
                        result["files"], SizeText(Convert.ToInt64(result["size"])), result["projects"]);
                    detail.Text = String.Join("     ", Enumerable.Range(0,4).Where(i => sizes.ContainsKey(KeysByRow[i]))
                        .Select(i => Names[i] + " " + SizeText(Convert.ToInt64(sizes[KeysByRow[i]])))) +
                        "\n原目录保留。外部原片与项目目录外的工程不会搬动。";
                    execute.Text = "开始迁移";
                    progress.Value = 0;
                }
            }
            catch (Exception ex)
            {
                ResetPreview();
                CheckRecovery();
                status.Text = recovery ? "恢复尚未完成，请保留迁移备份" : "尚未切换位置";
                detail.Text = ex.Message;
                MessageBox.Show(this, ex.Message + (applying ? "\n如有未启用的副本，请保留并检查。重新迁移请选择空目录。" : ""),
                                Text, MessageBoxButtons.OK, MessageBoxIcon.Warning);
            }
            finally
            {
                busy = false;
                close.Enabled = true;
                execute.Enabled = !done;
                foreach (var edit in edits) edit.Enabled = !done && !recovery;
            }
        }

        Dictionary<string,object> InvokeWorker(string input)
        {
            Launcher.Detect();
            using (var worker = new Worker())
            using (var child = Process.Start(worker.StartInfo()))
            {
                var err = child.StandardError.ReadToEndAsync();
                var bytes = Encoding.UTF8.GetBytes(input + "\n");
                child.StandardInput.BaseStream.Write(bytes, 0, bytes.Length);
                child.StandardInput.Close();
                var json = new JavaScriptSerializer();
                Dictionary<string,object> result = null;
                string error = null, line;
                while ((line = child.StandardOutput.ReadLine()) != null)
                {
                    var row = json.Deserialize<Dictionary<string,object>>(line);
                    if (row.ContainsKey("result")) result = (Dictionary<string,object>)row["result"];
                    if (row.ContainsKey("error")) error = (string)row["error"];
                    if (row.ContainsKey("progress"))
                    {
                        var value = (int)row["progress"];
                        string message = (string)row["message"];
                        BeginInvoke(new Action(() => {
                            if (!busy) return;
                            progress.Value = value;
                            status.Text = message + (value > 0 ? "  " + value + "%" : "");
                        }));
                    }
                }
                child.WaitForExit();
                if (error != null) throw new IOException(error);
                if (child.ExitCode != 0 || result == null)
                    throw new IOException("迁移工具未正常完成，请检查安装版本和文件完整性。\n" +
                        err.Result.Trim().Split('\n').Last());
                return result;
            }
        }
    }
}
