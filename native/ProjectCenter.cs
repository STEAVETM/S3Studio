using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Text;
using System.IO;
using System.Linq;
using System.Text.RegularExpressions;
using System.Windows.Forms;

namespace S3Studio
{
    // The launcher uses native controls, including actual tab stops, editable
    // fields and file dialogs. All artwork is drawn at the current screen DPI.
    internal static class Art
    {
        public static readonly Color Canvas = Color.FromArgb(28, 28, 31);
        public static readonly Color Panel = Color.FromArgb(38, 38, 42);
        public static readonly Color Border = Color.FromArgb(65, 65, 71);
        public static readonly Color Text = Color.FromArgb(246, 246, 248);
        public static readonly Color Subtle = Color.FromArgb(178, 179, 189);
        public static readonly Color Blue = Color.FromArgb(103, 178, 255);
        public static readonly Color Dark = Color.FromArgb(35, 61, 92);
        public static readonly Color Action = Color.FromArgb(0, 101, 215);
        public static readonly Color Focus = Color.FromArgb(123, 193, 255);

        public static void Prepare(Graphics g, float scale)
        {
            g.SmoothingMode = SmoothingMode.AntiAlias;
            g.TextRenderingHint = TextRenderingHint.AntiAliasGridFit;
            g.ScaleTransform(scale, scale);
        }

        public static void Box(Graphics g, float x, float y, float width, float height,
                               float radius, Color color, Color? stroke = null, float weight = 1)
        {
            float d = radius * 2;
            using (var p = new GraphicsPath())
            {
                p.AddArc(x, y, d, d, 180, 90);
                p.AddArc(x + width - d, y, d, d, 270, 90);
                p.AddArc(x + width - d, y + height - d, d, d, 0, 90);
                p.AddArc(x, y + height - d, d, d, 90, 90);
                p.CloseFigure();
                using (var b = new SolidBrush(color)) g.FillPath(b, p);
                if (stroke.HasValue)
                    using (var pen = new Pen(stroke.Value, weight)) g.DrawPath(pen, p);
            }
        }

        public static void Field(Graphics g, float x, float y, float w, float h, Control input)
        {
            Box(g, x, y, w, h, 9, Panel, input.ContainsFocus ? Focus : Color.FromArgb(78, 78, 84),
                input.ContainsFocus ? 2 : 1);
        }

        public static void Label(Graphics g, string text, float x, float y, float width, float h, float size,
                                 Color color, bool bold = false, StringAlignment align = StringAlignment.Near,
                                 bool path = false, string family = "Microsoft YaHei UI")
        {
            using (var font = new Font(family, size, bold ? FontStyle.Bold : FontStyle.Regular, GraphicsUnit.Pixel))
            using (var brush = new SolidBrush(color))
            using (var style = new StringFormat { LineAlignment = StringAlignment.Center, Alignment = align,
                    Trimming = path ? StringTrimming.EllipsisPath : StringTrimming.EllipsisCharacter,
                    FormatFlags = StringFormatFlags.NoWrap })
                g.DrawString(text ?? "", font, brush, new RectangleF(x, y, width, h), style);
        }

        public static void Glyph(Graphics g, string key, float x, float y, Color ink)
        {
            var state = g.Save();
            g.TranslateTransform(x, y);
            using (var p = new Pen(ink, 1.7f) { LineJoin = LineJoin.Round,
                                                StartCap = LineCap.Round, EndCap = LineCap.Round })
            {
                if (key == "add" || key == "minus") g.DrawLine(p, 3, 10, 17, 10);
                if (key == "add") g.DrawLine(p, 10, 3, 10, 17);
                if (key == "chevron")
                    g.DrawLines(p, new[]{new Point(5,8), new Point(10,13), new Point(15,8)});
                if (key == "update")
                {
                    g.DrawArc(p, 3, 3, 14, 14, -45, 270);
                    g.DrawLines(p, new[] {new Point(11,5), new Point(16,5), new Point(16,0)});
                    g.DrawLines(p, new[] {new Point(7,10), new Point(9,12), new Point(13,8)});
                }
                if (key == "tag" || key == "modes")
                {
                    if (key == "tag")
                    {
                        g.DrawPolygon(p, new[] {new Point(2,3), new Point(10,3), new Point(18,11),
                            new Point(11,18), new Point(2,9)});
                        g.DrawEllipse(p, 5.3f, 5.7f, 2, 2);
                    }
                    else
                        for (int i=0; i<4; i++) g.DrawRectangle(p, 2+9*(i%2), 2+9*(i/2), 6, 6);
                }
                if (key == "settings") {
                    for(int i=0;i<3;i++){
                        int cx=i==1?13:6,cy=4+i*6;
                        g.DrawLine(p,2,cy,cx-2,cy);g.DrawLine(p,cx+2,cy,18,cy);
                        g.DrawEllipse(p,cx-2,cy-2,4,4);
                    }
                }
                if (key == "open")
                {
                    g.DrawLines(p, new[] { new Point(2, 15), new Point(2, 4), new Point(8, 4),
                        new Point(10, 6), new Point(17, 6), new Point(17, 8) });
                    g.DrawPolygon(p, new[] { new Point(2, 16), new Point(5, 9), new Point(19, 9), new Point(16, 16) });
                }
                if (key == "copy")
                {
                    g.DrawRectangle(p, 7, 7, 11, 11);
                    g.DrawLines(p, new[] { new Point(4, 13), new Point(2, 13), new Point(2, 2),
                                          new Point(13, 2), new Point(13, 4) });
                }
                if (key == "remove") { g.DrawLine(p, 5, 5, 15, 15); g.DrawLine(p, 15, 5, 5, 15); }
                if (key == "next" || key == "previous")
                {
                    int a = key == "next" ? 7 : 13;
                    g.DrawLines(p, new[] { new Point(a, 4), new Point(20-a, 10), new Point(a, 16) });
                }
                if (key == "media")
                {
                    g.DrawRectangle(p, 1, 3, 18, 14);
                    g.DrawPolygon(p, new[] { new Point(8, 7), new Point(13, 10), new Point(8, 13) });
                }
            }
            g.Restore(state);
        }

        public static void Brand(Graphics g, float x, float y)
        {
            var state = g.Save();
            g.TranslateTransform(x, y);
            using (var tile = new GraphicsPath())
            using (var gradient = new LinearGradientBrush(new Point(4, 2), new Point(40, 44),
                      Color.FromArgb(118, 198, 255), Color.FromArgb(115, 115, 255)))
            using (var ink = new SolidBrush(Color.FromArgb(15, 25, 43)))
            {
                tile.AddArc(0, 0, 21, 21, 180, 90);
                tile.AddArc(23, 0, 21, 21, 270, 90);
                tile.AddArc(23, 23, 21, 21, 0, 90);
                tile.AddArc(0, 23, 21, 21, 90, 90);
                tile.CloseFigure();
                g.FillPath(gradient, tile);
                g.FillPolygon(ink, new[]{new Point(8,10), new Point(27,10), new Point(20,16), new Point(8,16)});
                g.FillPolygon(ink, new[]{new Point(8,28), new Point(20,28), new Point(27,34), new Point(8,34)});
                g.FillRectangle(ink, 8, 19, 9, 6);
                g.FillPolygon(ink, new[]{new Point(21,12), new Point(38,22), new Point(21,32)});
            }
            g.Restore(state);
        }
    }

    internal sealed class ActionButton : Button
    {
        public float ScaleUnit = 1;
        public string Glyph, Shortcut;
        public bool Primary, Quiet, Selected;
        public Recent Entry;
        public bool Missing;
        bool hover, down, space;

        public ActionButton()
        {
            FlatStyle = FlatStyle.Flat;
            FlatAppearance.BorderSize = 0;
            Cursor = Cursors.Hand;
            SetStyle(ControlStyles.UserPaint | ControlStyles.AllPaintingInWmPaint | ControlStyles.Opaque |
                     ControlStyles.OptimizedDoubleBuffer | ControlStyles.ResizeRedraw, true);
        }

        protected override void OnMouseEnter(EventArgs e) { base.OnMouseEnter(e); hover = true; Invalidate(); }
        protected override void OnMouseLeave(EventArgs e) { base.OnMouseLeave(e); hover = down = false; Invalidate(); }
        protected override void OnMouseDown(MouseEventArgs e) { base.OnMouseDown(e); down = e.Button == MouseButtons.Left; Invalidate(); }
        protected override void OnMouseUp(MouseEventArgs e) { base.OnMouseUp(e); down = false; Invalidate(); }
        protected override void OnMouseCaptureChanged(EventArgs e) { base.OnMouseCaptureChanged(e); if (!Capture) { down = false; Invalidate(); } }
        protected override void OnGotFocus(EventArgs e) { base.OnGotFocus(e); Invalidate(); }
        protected override void OnLostFocus(EventArgs e) { base.OnLostFocus(e); down = space = false; Invalidate(); }
        protected override void OnKeyDown(KeyEventArgs e) { base.OnKeyDown(e); if (e.KeyCode == Keys.Space) { space = true; Invalidate(); } }
        protected override void OnKeyUp(KeyEventArgs e) { if (e.KeyCode == Keys.Space) { space = false; Invalidate(); } base.OnKeyUp(e); }

        protected override void OnPaint(PaintEventArgs e)
        {
            var g = e.Graphics;
            // The pooled WinForms buffer can contain pixels from any control.
            // Paint the entire local surface before antialiasing the rounded path.
            g.Clear(BackColor);
            Art.Prepare(g, ScaleUnit);
            float w = Width / ScaleUnit, h = Height / ScaleUnit;
            bool hot = Enabled && hover, pressed = Enabled && (down || space);
            bool accent = Primary && Enabled;
            Color ink = !Enabled ? Color.FromArgb(145, 146, 156) : accent ? Color.White : Art.Text;
            Color fill;
            if (accent)
                fill = pressed ? Color.FromArgb(0, 76, 168) : hot ? Color.FromArgb(0, 111, 228) : Art.Action;
            else if (Selected)
                fill = pressed ? Color.FromArgb(45, 65, 91) : hot ? Color.FromArgb(54, 79, 109) : Art.Dark;
            else if (Quiet)
                fill = pressed ? Color.FromArgb(68, 68, 73) : hot ? Color.FromArgb(55, 55, 60) : BackColor;
            else
                fill = pressed ? Color.FromArgb(45, 45, 49) : hot ? Color.FromArgb(76, 76, 82) :
                       Enabled ? Color.FromArgb(59, 59, 64) : Color.FromArgb(46, 46, 50);
            float r = h >= 44 ? 10 : 8;
            if (Focused && ShowFocusCues)
                Art.Box(g, 1, 1, w-2, h-2, r+1, BackColor, Art.Focus, 2);
            Color? edge = Quiet || Selected ? (Color?)null : Color.FromArgb(Enabled ? 28 : 12, Color.White);
            Art.Box(g, 2.5f, 2.5f, w-5, h-5, r, fill, edge, 1 / ScaleUnit);
            if (Entry != null)
            {
                var tint = Missing ? Color.FromArgb(208, 157, 125) : Art.Blue;
                Art.Box(g, 11, (h-34)/2, 34, 34, 7, Art.Dark);
                Art.Glyph(g, "media", 18, (h-20)/2, tint);
                Art.Label(g, Entry.Name, 55, 5, w-196, 24, 15, ink, true);
                Art.Label(g, Path.GetDirectoryName(Entry.Path), 55, 29, w-70, 22, 12, Art.Subtle, false,
                          StringAlignment.Near, true);
                Art.Label(g, Missing ? "文件已移动" : Entry.When, w-149, 6, 136, 22, 12,
                          Missing ? tint : Art.Subtle, false, StringAlignment.Far);
            }
            else if (String.IsNullOrEmpty(Text))
                Art.Glyph(g, Glyph, (w-20)/2, (h-20)/2, hot ? Art.Blue : Enabled ? Art.Subtle : ink);
            else if (Glyph == null)
                Art.Label(g, Text, 0, 0, w, h, 14, ink, Primary, StringAlignment.Center);
            else
            {
                Art.Glyph(g, Glyph, 15, (h-20)/2, accent || !Enabled ? ink : Art.Blue);
                bool hasKey = !String.IsNullOrEmpty(Shortcut);
                Art.Label(g, Text, 44, 0, w - (hasKey ? 120 : 52), h, 14, ink, accent || Selected);
                if (hasKey)
                    Art.Label(g, Shortcut, w-78, 0, 60, h, 13, accent ? Color.White : Art.Subtle,
                              false, StringAlignment.Far, false, "Segoe UI");
            }
        }
    }

    internal sealed class ProjectCenter : Form
    {
        readonly float scale;
        readonly ToolTip tips = new ToolTip();
        readonly ActionButton[] rows = new ActionButton[6], forget = new ActionButton[6];
        readonly List<Control> fields = new List<Control>();
        readonly ActionButton next, previous, commit, chooseSource, newProject, migrate;
        readonly TextBox title, folder, source;
        List<Recent> records = new List<Recent>();
        int page;
        bool creating, migrating;
        string error;
        public Request Selection { get; private set; }

        public ProjectCenter()
        {
            Text = Program.Product + "   ·   工程中心";
            Program.Theme(this);
            FormBorderStyle = FormBorderStyle.FixedSingle;
            StartPosition = FormStartPosition.CenterScreen;
            MaximizeBox = false;
            AutoScaleMode = AutoScaleMode.None;
            BackColor = Art.Canvas;
            DoubleBuffered = true;
            KeyPreview = true;
            AllowDrop = true;
            var bounds = Screen.FromPoint(Cursor.Position).WorkingArea;
            using (var g = Graphics.FromHwnd(IntPtr.Zero))
                scale = Math.Min(g.DpiX / 96f, Math.Min((bounds.Width-36)/928f, (bounds.Height-72)/560f));
            ClientSize = new Size(P(928), P(560));
            newProject = Add("新建工程", 20, 109, 240, 48, () => CreatePage(false), "add", true, "Ctrl+N");
            Add("打开工程", 20, 162, 240, 48, Open, "open", false, "Ctrl+O");
            migrate = Add("迁移旧版工程", 20, 215, 240, 48, () => CreatePage(true), "copy");
            migrate.Quiet = true;
            Add("素材库", 20, 290, 240, 48, OpenLibrary, "media", false, "Ctrl+L").Quiet = true;
            Add("检查更新", 20, 372, 240, 48, () => UpdateDialog.Check(this, scale), "update").Quiet = true;
            Add("关于与第三方许可", 20, 425, 240, 48, ShowLicenses, "open").Quiet = true;
            Add("首选项", 20, 490, 240, 48, EditPreferences, "settings", false, "Ctrl+,").Quiet = true;
            for (int i = 0; i < rows.Length; i++)
            {
                int slot = i;
                rows[i] = Add("", 312, 92 + i*63, 538, 58, () => Choose(rows[slot].Entry.Path));
                rows[i].Quiet = true;
                forget[i] = Add("", 857, 103 + i*63, 36, 36, () => Forget(rows[slot].Entry), "remove");
                forget[i].Quiet = true;
                forget[i].AccessibleName = "从最近列表移除";
                tips.SetToolTip(forget[i], "仅从最近列表移除");
            }
            previous = Add("", 807, 487, 39, 36, () => { page--; RefreshRows(); }, "previous");
            next = Add("", 854, 487, 39, 36, () => { page++; RefreshRows(); }, "next");
            previous.AccessibleName = "上一页";
            next.AccessibleName = "下一页";
            title = Field(333, 160, 543);
            title.MaxLength = 160;
            folder = Field(333, 243, 444);
            fields.Add(Add("浏览…", 796, 232, 95, 44, Browse));
            source = Field(333, 326, 444);
            source.ReadOnly = true;
            chooseSource = Add("选择…", 796, 315, 95, 44, PickLegacy);
            fields.Add(chooseSource);
            fields.Add(Add("取消", 637, 477, 124, 44, ResetPage));
            commit = Add("创建工程", 767, 477, 124, 44, CreateProject, null, true);
            fields.Add(commit);
            DragEnter += (s,e) => { e.Effect = Dropped(e) == null ? DragDropEffects.None : DragDropEffects.Copy; };
            DragDrop += (s,e) => { string path = Dropped(e); if (path != null) Choose(path); };
            MouseWheel += (s,e) => {
                if (!creating) { page += e.Delta < 0 ? 1 : -1; RefreshRows(); }
            };
            Activated += delegate { if (!creating) RefreshRows(); };
            Shown += delegate { WarnIfLow(); };
            ResetPage();
        }

        int P(int unit) { return (int)Math.Round(unit * scale); }

        ActionButton Add(string text, int x, int y, int width, int height, Action action,
                         string glyph = null, bool primary = false, string shortcut = null)
        {
            var button = new ActionButton { ScaleUnit = scale, Text = text, Glyph = glyph,
                Bounds = new Rectangle(P(x), P(y), P(width), P(height)), Shortcut = shortcut,
                Primary = primary, BackColor = x < 280 ? Art.Panel : Art.Canvas, TabIndex = Controls.Count };
            button.Click += delegate { action(); };
            Controls.Add(button);
            return button;
        }

        TextBox Field(int x, int y, int width)
        {
            var box = new TextBox { Bounds = new Rectangle(P(x), P(y), P(width), P(24)),
                BackColor = Art.Panel, ForeColor = Art.Text, BorderStyle = BorderStyle.None,
                Font = new Font("Microsoft YaHei UI", 14 * scale, GraphicsUnit.Pixel), TabIndex = Controls.Count };
            box.TextChanged += delegate { error = null; Invalidate(); };
            box.GotFocus += delegate { Invalidate(); };
            box.LostFocus += delegate { Invalidate(); };
            Controls.Add(box);
            fields.Add(box);
            return box;
        }

        void RefreshRows()
        {
            records = Recent.Read();
            page = Math.Max(0, Math.Min(page, (records.Count - 1)/rows.Length));
            for (int i = 0; i < rows.Length; i++)
            {
                int index = page * rows.Length + i;
                rows[i].Visible = forget[i].Visible = !creating && index < records.Count;
                if (index >= records.Count) continue;
                var entry = records[index];
                rows[i].Entry = entry;
                rows[i].Missing = !File.Exists(entry.Path);
                rows[i].AccessibleName = entry.Name;
                tips.SetToolTip(rows[i], entry.Path);
                rows[i].Invalidate();
            }
            next.Visible = previous.Visible = !creating && records.Count > rows.Length;
            previous.Enabled = page > 0;
            next.Enabled = (page+1)*rows.Length < records.Count;
            Invalidate();
        }

        void Forget(Recent entry)
        {
            try { Recent.Update(entry.Path, null); }
            catch (DiskSpaceException ex) {
                MessageBox.Show(this, ex.Message, Text, MessageBoxButtons.OK, MessageBoxIcon.Warning);
            }
            RefreshRows();
        }

        void ResetPage()
        {
            creating = migrating = false;
            newProject.Primary = true;
            newProject.Selected = migrate.Selected = false;
            newProject.Invalidate();
            migrate.Invalidate();
            error = null;
            foreach (var field in fields) field.Visible = false;
            AcceptButton = null;
            RefreshRows();
        }

        void WarnIfLow()
        {
            var settings=Settings.Load();
            DiskSpace.Warn(this, Program.Home, settings.workspace, settings.sharedIndex, settings.sharedFolder);
        }

        void EditPreferences()
        {
            string previous=Settings.Load().workspace;
            if(Preferences.Edit(this)){
                if(String.IsNullOrWhiteSpace(folder.Text) || folder.Text==previous)
                    folder.Text=Settings.Load().workspace;
                WarnIfLow();
            }
        }

        void OpenLibrary()
        {
            try
            {
                Process.Start(new ProcessStartInfo(Application.ExecutablePath, "--library") {
                    UseShellExecute=false, WorkingDirectory=Program.Root }).Dispose();
            }
            catch (Exception ex)
            {
                MessageBox.Show(this,"无法打开素材库。"+ex.Message,Text,MessageBoxButtons.OK,MessageBoxIcon.Warning);
            }
        }

        void CreatePage(bool migration)
        {
            creating = true;
            migrating = migration;
            newProject.Primary = false;
            newProject.Selected = !migration;
            migrate.Selected = migration;
            newProject.Invalidate();
            migrate.Invalidate();
            foreach (var field in fields) field.Visible = true;
            source.Visible = chooseSource.Visible = migration;
            commit.Text = migration ? "复制并打开" : "创建工程";
            title.Text = (migration ? "旧库副本 " : "新工程 ") + DateTime.Today.ToString("yyyy-MM-dd");
            if (String.IsNullOrWhiteSpace(folder.Text))
                folder.Text = Settings.Load().workspace;
            error = null;
            AcceptButton = commit;
            RefreshRows();
            title.Focus();
            title.SelectAll();
        }

        string Dropped(DragEventArgs args)
        {
            var files = args.Data.GetData(DataFormats.FileDrop) as string[];
            return files != null && files.Length == 1 &&
                   files[0].EndsWith(".s3proj", StringComparison.OrdinalIgnoreCase) ? files[0] : null;
        }

        void Open()
        {
            using (var dialog = new OpenFileDialog { Title = "打开工程", Filter = "S3 Studio 工程 (*.s3proj)|*.s3proj",
                    CheckFileExists = true, RestoreDirectory = true, Multiselect = false })
                if (dialog.ShowDialog(this) == DialogResult.OK) Choose(dialog.FileName);
        }

        void Browse()
        {
            using (var dialog = new FolderBrowserDialog { SelectedPath = folder.Text, Description = "选择保存工程的父目录" })
                if (dialog.ShowDialog(this) == DialogResult.OK) folder.Text = dialog.SelectedPath;
        }

        void PickLegacy()
        {
            using (var dialog = new OpenFileDialog { Title = "选择可信的 1.1 素材库", Filter = "旧版素材库 (library.db)|library.db",
                    CheckFileExists = true, RestoreDirectory = true, Multiselect = false })
                if (dialog.ShowDialog(this) == DialogResult.OK) source.Text = dialog.FileName;
        }

        void Choose(string path)
        {
            try
            {
                var request = new Request { Project = path };
                request.Validate();
                Selection = request;
                DialogResult = DialogResult.OK;
            }
            catch (Exception ex) { MessageBox.Show(this, ex.Message, Text, MessageBoxButtons.OK, MessageBoxIcon.Warning); }
        }

        void CreateProject()
        {
            try
            {
                var name = title.Text;
                if (String.IsNullOrWhiteSpace(name) || name != name.Trim() || name.EndsWith(".") ||
                    name.IndexOfAny(Path.GetInvalidFileNameChars()) >= 0 ||
                    Regex.IsMatch(name.Split('.')[0].TrimEnd(), @"^(CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(LPT|COM)[0-9¹²³])$", RegexOptions.IgnoreCase))
                    throw new ArgumentException("请输入有效的工程名称，首尾不能含空格，末尾不能是句点。");
                if (!Regex.IsMatch(folder.Text, @"^[A-Za-z]:[\\/]"))
                    throw new ArgumentException("请指定本机磁盘上的保存位置。");
                string root = Path.GetFullPath(Path.Combine(folder.Text, name));
                if (File.Exists(root) || Directory.Exists(root) && Directory.EnumerateFileSystemEntries(root).Any())
                    throw new IOException("同名文件夹已有内容，请更换工程名称或保存位置。");
                if (migrating && String.IsNullOrEmpty(source.Text))
                    throw new IOException("请先选择要复制的旧版 library.db 素材库。");
                var request = new Request { Project = Path.Combine(root, name + ".s3proj"),
                                            Create = true, Legacy = migrating ? source.Text : null };
                request.Validate();
                Selection = request;
                DialogResult = DialogResult.OK;
            }
            catch (DiskSpaceException ex) {
                MessageBox.Show(this, ex.Message, Text, MessageBoxButtons.OK, MessageBoxIcon.Warning);
            }
            catch (Exception ex) { error = ex.Message; Invalidate(); }
        }

        protected override bool ProcessCmdKey(ref Message msg, Keys key)
        {
            if (key == (Keys.Control | Keys.N)) { CreatePage(false); return true; }
            if (key == (Keys.Control | Keys.O)) { Open(); return true; }
            if (key == (Keys.Control | Keys.L)) { OpenLibrary(); return true; }
            if (key == (Keys.Control | Keys.Oemcomma)) { EditPreferences(); return true; }
            if (key == Keys.Escape && creating) { ResetPage(); return true; }
            return base.ProcessCmdKey(ref msg, key);
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            var g = e.Graphics;
            Art.Prepare(g, scale);
            using (var background = new SolidBrush(Art.Panel)) g.FillRectangle(background, 0, 0, 280, 560);
            using (var line = new Pen(Art.Border)) g.DrawLine(line, 280, 0, 280, 560);
            using (var line = new Pen(Art.Border, 1/scale))
            {
                g.DrawLine(line, 30, 276, 250, 276);
                g.DrawLine(line, 30, 478, 250, 478);
            }
            Art.Brand(g, 31, 35);
            Art.Label(g, Program.Product, 86, 28, 178, 32, 22, Art.Text, true, StringAlignment.Near, false, "Segoe UI");
            Art.Label(g, "版本 " + Application.ProductVersion, 87, 59, 164, 22, 12, Art.Subtle);
            if (creating) PaintCreate(g);
            else PaintRecent(g);
        }

        void ShowLicenses()
        {
            string dir = AppDomain.CurrentDomain.BaseDirectory;
            using (Form view = new Form())
            {
                view.Text = Program.Product + "  " + Application.ProductVersion + "   ·   关于与第三方许可";
                view.StartPosition = FormStartPosition.CenterParent;
                view.ClientSize = new Size(P(716), P(475));
                view.BackColor = Art.Canvas;
                view.MinimizeBox = false;
                var tabs = new TabControl { Dock=DockStyle.Fill, Font=new Font("Microsoft YaHei UI", 10) };
                var files = new List<string>{ Path.Combine(dir, "THIRD_PARTY.md"), Path.Combine(dir, "LICENSE") };
                string licenses = Path.Combine(dir, "licenses");
                if (Directory.Exists(licenses)) files.AddRange(Directory.EnumerateFiles(licenses, "*", SearchOption.AllDirectories));
                foreach (string file in Directory.EnumerateFiles(dir, "*.txt"))
                    if (Path.GetFileName(file).StartsWith("WebView2.") || Path.GetFileName(file)=="rnnoise.LICENSE.txt") files.Add(file);
                foreach (string file in files)
                {
                    if (!File.Exists(file)) continue;
                    var page = new TabPage(file==files[0] ? "第三方声明" : Path.GetFileNameWithoutExtension(file));
                    var text = new RichTextBox { Dock=DockStyle.Fill, ReadOnly=true, BorderStyle=BorderStyle.None,
                        BackColor=Art.Canvas, ForeColor=Art.Text, DetectUrls=false, WordWrap=true, Text=File.ReadAllText(file) };
                    page.Padding = new Padding(P(12));
                    page.BackColor = Art.Canvas;
                    page.Controls.Add(text);
                    tabs.TabPages.Add(page);
                }
                view.Controls.Add(tabs);
                view.ShowDialog(this);
            }
        }

        void PaintCreate(Graphics g)
        {
            Art.Label(g, migrating ? "迁移旧版工程" : "新建工程", 316, 31, 565, 40, 23, Art.Text, true);
            Art.Label(g, migrating ? "仅选择可信的 1.1 素材库。复制剪辑记录和工程配乐，保留旧库。" :
                      "工程和自动备份将保存在独立文件夹，录像保留在原位。", 317, 74, 572, 24, 13, Art.Subtle);
            Art.Label(g, "工程名称", 318, 120, 500, 26, 13, Art.Text, true);
            Art.Label(g, "保存位置", 318, 203, 500, 26, 13, Art.Text, true);
            Art.Field(g, 320, 151, 568, 39, title);
            Art.Field(g, 320, 234, 467, 39, folder);
            if (migrating)
            {
                Art.Label(g, "旧版素材库", 318, 286, 550, 26, 13, Art.Text, true);
                Art.Field(g, 320, 317, 467, 39, source);
            }
            float y = migrating ? 382 : 315;
            Art.Label(g, "新工程文件", 318, y, 545, 21, 13, Art.Subtle);
            Art.Label(g, folder.Text.TrimEnd('\\','/') + "\\" + title.Text + "\\" + title.Text + ".s3proj",
                      318, y+25, 570, 23, 13, Art.Blue, false, StringAlignment.Near, true);
            if (error != null) Art.Label(g, error, 318, 435, 570, 30, 13, Color.FromArgb(255, 168, 139));
        }

        void PaintRecent(Graphics g)
        {
            Art.Label(g, "最近工程", 316, 31, 390, 40, 23, Art.Text, true);
            if (records.Count == 0)
            {
                using (var line = new Pen(Art.Border)) g.DrawLine(line, 320, 86, 889, 86);
                var state = g.Save();
                g.TranslateTransform(605, 239);
                g.RotateTransform(-12);
                Art.Box(g, -78, -45, 131, 86, 10, Color.FromArgb(36, 40, 72), Color.FromArgb(79, 77, 129));
                g.RotateTransform(20);
                Art.Box(g, -48, -46, 131, 86, 10, Color.FromArgb(28, 48, 78), Color.FromArgb(60, 92, 140));
                g.Restore(state);
                Art.Box(g, 541, 204, 128, 86, 10, Color.FromArgb(39, 58, 89), Color.FromArgb(90, 138, 207));
                using (var b = new SolidBrush(Art.Blue))
                    g.FillPolygon(b, new[] { new Point(596, 227), new Point(625, 244), new Point(596, 261) });
                Art.Box(g, 553, 275, 103, 3, 1, Color.FromArgb(79, 99, 133));
                Art.Box(g, 553, 275, 43, 3, 1, Art.Blue);
                Art.Label(g, "还没有最近打开的工程", 308, 326, 594, 33, 18, Art.Text, true, StringAlignment.Center);
                Art.Label(g, "新建工程，或把 .s3proj 文件拖到这里。", 308, 365, 594, 28, 14, Art.Subtle, false, StringAlignment.Center);
                return;
            }
            Art.Label(g, "上次打开", 720, 41, 115, 28, 12, Art.Subtle, false, StringAlignment.Far);
            using (var line = new Pen(Art.Border)) g.DrawLine(line, 320, 82, 889, 82);
            Art.Label(g, "共 " + records.Count + " 个工程", 317, 487, 275, 36, 13, Art.Subtle);
            if (records.Count > rows.Length)
                Art.Label(g, (page+1) + " / " + ((records.Count+5)/6), 666, 487, 133, 36, 13,
                          Art.Subtle, false, StringAlignment.Far);
        }

        protected override void Dispose(bool disposing)
        {
            if (disposing) tips.Dispose();
            base.Dispose(disposing);
        }
    }
}
