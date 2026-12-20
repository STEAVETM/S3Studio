using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Forms;

namespace S3Studio
{
    internal sealed class DiskSpaceException : IOException
    {
        public DiskSpaceException(string message) : base(message) { }
    }

    internal static class DiskSpace
    {
        const ulong GB = 1UL << 30;

        [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
        static extern bool GetDiskFreeSpaceEx(string directory, out ulong available, IntPtr total, IntPtr free);

        // Ask Windows about the target folder, including mounted volumes and junctions.
        // Do not create the path just to measure available space.
        public static void Require(string path)
        {
            int reserve = Settings.ReadReserve();
            if (reserve == 0) return;
            string folder = Path.GetFullPath(path);
            while (folder != null && !Directory.Exists(folder)) folder = Path.GetDirectoryName(folder);
            ulong available;
            if (folder == null || !GetDiskFreeSpaceEx(folder, out available, IntPtr.Zero, IntPtr.Zero))
                throw new DiskSpaceException("无法读取目标磁盘的可用空间，请检查保存位置。\n" + path);
            Check(folder, available, reserve);
        }

        internal static void Check(string folder, ulong available, int reserve)
        {
            if (available < (ulong)reserve * GB)
                throw new DiskSpaceException(String.Format(
                    "磁盘空间不足。当前可用 {0:0.##} GB，低于 {1} GB 红线，已暂停向该磁盘写入新内容。\n{2}\n\n" +
                    "请释放磁盘空间，或在「首选项 → 存储位置」调整磁盘空间红线。",
                    Math.Floor((double)available / GB * 100) / 100, reserve, folder));
        }

        public static void Warn(Form owner, params string[] paths)
        {
            try { foreach (var path in paths) Require(path); }
            catch (DiskSpaceException ex) {
                MessageBox.Show(owner, ex.Message, Program.Product, MessageBoxButtons.OK, MessageBoxIcon.Warning);
            }
        }
    }

    internal sealed class Settings
    {
        public string workspace {get;set;}
        public string sharedFolder {get;set;}
        public string sharedIndex {get;set;}
        public bool autoArchive {get;set;}
        public string analysisDevice {get;set;}
        public int diskReserveGB {get;set;}
        // Null also represents installations from before the first-launch choice.
        public bool? autoCheckUpdates {get;set;}
        public bool? autoDownloadPatches {get;set;}
        // Opt-in only. Missing values in older settings do not trigger a new prompt.
        public bool participateInBeta {get;set;}

        internal bool NeedsUpdateChoice()
        {
            return !autoCheckUpdates.HasValue || !autoDownloadPatches.HasValue;
        }
        public decimal gap {get;set;}
        public decimal musicGain {get;set;}
        public decimal gameGain {get;set;}
        public decimal fade {get;set;}
        public int renderResolution {get;set;}
        public int renderFps {get;set;}
        public string mask {get;set;}
        public string[] customWeapons {get;set;}
        public string[] enabledWeapons {get;set;}
        public string[] enabledModes {get;set;}
        internal static readonly string[] GameModes={"塔楼","鱼虎","区域","蛤蜊","占地","祭典","三色"};

        internal static readonly string[] Presets={"射击枪","爆破枪","滚筒","笔刷","蓄力狙击枪","泼桶",
            "旋转枪","机动枪","伞","猎鱼弓","刮水刀","中刷","其他"};
        internal static bool ValidLabel(string name)
        {
            return !String.IsNullOrWhiteSpace(name) && name.Length<=32 && name==name.Trim() &&
                !Regex.IsMatch(name,@"[\p{Cc}\p{Cf}\p{Zl}\p{Zp}]") &&
                !new[]{"武器待确认","待确认","全部武器"}.Contains(name);
        }

        public Settings()
        {
            string user=Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
            workspace=Path.Combine(user,"Documents","S3 Studio Projects");
            sharedFolder=String.IsNullOrEmpty(Environment.GetEnvironmentVariable("S3STUDIO2_HOME"))
                ? Path.Combine(user,"Videos","S3 Studio Media") : Path.Combine(Program.Home,"Media");
            sharedIndex=Path.Combine(Program.Home,"Shared");
            autoArchive=true;
            diskReserveGB=8;
            gap=5; musicGain=0.80m; gameGain=0.22m; fade=0.35m;
            renderResolution=1080; renderFps=60; mask="smart";
            customWeapons=new string[0]; enabledWeapons=Presets.ToArray();
            enabledModes=GameModes.ToArray();
        }

        static string FileName { get { return Path.Combine(Program.Home,"Preferences.json"); } }
        static string Hash()
        {
            if (!File.Exists(FileName)) return "";
            using (var h=SHA256.Create())
            using (var f=File.OpenRead(FileName))
                return Convert.ToBase64String(h.ComputeHash(f));
        }
        static int Reserve(Dictionary<string,object> data)
        {
            object value;
            return data.TryGetValue("diskReserveGB",out value) && value is int &&
                   (int)value>=0 && (int)value<=1024 ? (int)value : 8;
        }
        public static int ReadReserve()
        {
            try { return File.Exists(FileName) ? Reserve(Program.Read<Dictionary<string,object>>(FileName)) : 8; }
            catch { return 8; }
        }
        public static Settings Load()
        {
            int reserve=8;
            try {
                if (!File.Exists(FileName)) return new Settings();
                var data=Program.Read<Dictionary<string,object>>(FileName);
                reserve=Reserve(data);
                foreach (string key in new[]{"autoCheckUpdates","autoDownloadPatches","participateInBeta"})
                    if (data.ContainsKey(key) && !(data[key] is bool)) data.Remove(key);
                data["diskReserveGB"]=reserve;
                object device;
                if (data.TryGetValue("analysisDevice",out device) && device!=null &&
                    (!(device is string) || !String.IsNullOrEmpty((string)device) && !ValidDevice((string)device)))
                    data["analysisDevice"]="cpu";
                // Keep existing export choices once when reading pre-split preferences.
                object legacy;
                bool small=data.TryGetValue("profile",out legacy) && Equals(legacy,"sample");
                data.Remove("profile");
                object choice;
                if(!data.TryGetValue("renderResolution",out choice) || !(choice is int) || !new[]{480,720,1080}.Contains((int)choice))
                    data["renderResolution"]=small?720:1080;
                if(!data.TryGetValue("renderFps",out choice) || !(choice is int) || ((int)choice!=30 && (int)choice!=60))
                    data["renderFps"]=small?30:60;
                var saved=new JavaScriptSerializer().ConvertToType<Settings>(data);
                saved.customWeapons=(saved.customWeapons??new string[0]).Where(ValidLabel)
                    .Except(Presets).Take(64).ToArray();
                saved.enabledWeapons=Presets.Concat(saved.customWeapons)
                    .Intersect(saved.enabledWeapons??Presets).ToArray();
                saved.enabledModes=GameModes.Intersect(saved.enabledModes??GameModes).ToArray();
                saved.Validate();
                return saved;
            } catch { return new Settings {diskReserveGB=reserve}; }
        }
        public static string Version()
        {
            try { return Hash(); } catch { return "read-error"; }
        }
        static string Location(string value)
        {
            if (String.IsNullOrWhiteSpace(value) || !Regex.IsMatch(value.Trim(),@"^[a-zA-Z]:[\\/]") ||
                value.Trim().Substring(2).IndexOfAny(new [] {':','*','?','<','>','|','"'})>=0)
                throw new IOException("请输入本机文件夹的绝对路径。");
            string p=Path.GetFullPath(value.Trim()).TrimEnd('\\','/');
            if (p.Length<=3 || File.Exists(p) || p.Split('\\').Skip(1).Any(x=>x.EndsWith(".") || x.EndsWith(" ")))
                throw new IOException("请选择有效的文件夹，不能使用盘符根目录或文件。");
            return p;
        }
        internal static bool ValidDevice(string value)
        {
            return value!=null && Regex.IsMatch(value,@"\A(cpu|gpu:(0|[1-9][0-9]?))\z");
        }
        void Validate()
        {
            workspace=Location(workspace);
            sharedFolder=Location(sharedFolder);
            sharedIndex=Location(sharedIndex);
            if ((!String.IsNullOrEmpty(analysisDevice) && !ValidDevice(analysisDevice)) ||
                diskReserveGB<0 || diskReserveGB>1024 ||
                gap<.5m || gap>12 || gameGain<0 || gameGain>1 || musicGain<0 || musicGain>1 ||
                fade<0 || fade>10 || !new[]{480,720,1080}.Contains(renderResolution) ||
                (renderFps!=30 && renderFps!=60) ||
                (mask!="strict" && mask!="smart" && mask!="off"))
                throw new IOException("参数超出可用范围。");
        }
        public void Save(string expected)
        {
            Validate();
            SaveValue(expected,this);
        }
        public static void RememberUpdates(bool enabled,string expected,bool? download=null)
        {
            // Preserve the rest of an older settings file as-is, including unknown fields.
            var data=File.Exists(FileName)?Program.Read<Dictionary<string,object>>(FileName):new Dictionary<string,object>();
            data["autoCheckUpdates"]=enabled;
            if (download.HasValue) data["autoDownloadPatches"]=download.Value;
            SaveValue(expected,data);
        }
        static void SaveValue(string expected,object value)
        {
            using (var mutex=new Mutex(false,@"Local\S3Studio2Preferences"))
            {
                try {
                    if (!mutex.WaitOne(2000)) throw new IOException("其他窗口正在保存首选项，请稍后重试。");
                } catch (AbandonedMutexException) { }
                try {
                    if (expected!=Hash()) throw new IOException("首选项已在另一个窗口更新。请取消并重新打开。");
                    // The user must always be able to lower or disable the reserve.
                    var settings=value as Settings;
                    if (settings==null || settings.diskReserveGB==ReadReserve()) DiskSpace.Require(FileName);
                    if (settings!=null && File.Exists(FileName)) {
                        var data=Program.Read<Dictionary<string,object>>(FileName);
                        data.Remove("profile");
                        foreach(var property in typeof(Settings).GetProperties())
                            data[property.Name]=property.GetValue(settings,null);
                        value=data;
                    }
                    Program.Write(FileName,value,true);
                } finally { mutex.ReleaseMutex(); }
            }
        }
    }

    internal sealed class AnalysisChoice
    {
        public string id {get;set;}
        public string name {get;set;}

        // Project Center can open this dialog without a running project server.
        internal static AnalysisChoice[] Read()
        {
            var start=new ProcessStartInfo(Path.Combine(Program.Root,"runtime","python.exe"),
                "-I -B -X utf8 environment.pyc --analysis-devices") {
                UseShellExecute=false, WorkingDirectory=Program.Root, CreateNoWindow=true,
                RedirectStandardOutput=true, StandardOutputEncoding=System.Text.Encoding.UTF8
            };
            using (var process=Process.Start(start)) {
                var output=process.StandardOutput.ReadToEndAsync();
                if(!process.WaitForExit(8000)) {
                    process.Kill();
                    throw new TimeoutException();
                }
                if(process.ExitCode!=0)throw new IOException();
                var rows=new JavaScriptSerializer().Deserialize<AnalysisChoice[]>(output.GetAwaiter().GetResult());
                if(rows==null || rows.Length==0 || rows.Any(d=>d==null || !Settings.ValidDevice(d.id) ||
                    String.IsNullOrWhiteSpace(d.name)) || rows.Last().id!="cpu" ||
                    rows.Select(d=>d.id).Distinct().Count()!=rows.Length)
                    throw new InvalidDataException();
                return rows;
            }
        }

        internal static int Resolve(AnalysisChoice[] rows,string value)
        {
            if(String.IsNullOrEmpty(value))return 0;
            int index=Array.FindIndex(rows,d=>d.id==value);
            return index>=0?index:rows.Length-1;
        }
    }

    // Keep the native list, keyboard navigation and accessible combo box role.
    // Only the closed face is painted here, on the same surface as the text fields.
    internal sealed class PreferenceChoice : ComboBox
    {
        readonly float scale;
        public PreferenceChoice(float unit)
        {
            scale=unit;
            DropDownStyle=ComboBoxStyle.DropDownList;
            FlatStyle=FlatStyle.Flat;
            DrawMode=DrawMode.OwnerDrawFixed;
            ItemHeight=(int)Math.Round(26*unit);
            SetStyle(ControlStyles.UserPaint | ControlStyles.AllPaintingInWmPaint |
                     ControlStyles.OptimizedDoubleBuffer, true);
        }
        protected override void OnSelectedIndexChanged(EventArgs e) { base.OnSelectedIndexChanged(e); Invalidate(); }
        protected override void OnDropDownClosed(EventArgs e) { base.OnDropDownClosed(e); Invalidate(); }
        protected override void OnPaint(PaintEventArgs e)
        {
            var g=e.Graphics;
            g.Clear(BackColor);
            Art.Prepare(g,scale);
            float w=Width/scale,h=Height/scale;
            Art.Label(g,Text,1,0,w-24,h,14,Art.Text);
            Art.Glyph(g,"chevron",w-21,(h-20)/2,Art.Subtle);
        }
    }

    internal sealed class Preferences : Form
    {
        readonly float scale;
        readonly string version;
        readonly List<Control> storage=new List<Control>(), edit=new List<Control>(), weapons=new List<Control>();
        readonly ActionButton storeTab, editTab, weaponTab, modeTab, analysisTab, removeWeapon;
        readonly List<Control> modes=new List<Control>();
        readonly List<CheckBox> modeBoxes=new List<CheckBox>();
        readonly List<CheckBox> presets=new List<CheckBox>();
        readonly TextBox customName;
        readonly CheckedListBox custom;
        readonly TextBox work, media, index;
        readonly CheckBox archive, autoUpdates, autoPatches, beta;
        readonly bool initialBeta;
        bool checkAfterSave;
        readonly NumericUpDown gap, game, music, fade, reserve;
        readonly ComboBox resolution, fps, mask, device;
        AnalysisChoice[] devices;
        string savedDevice;
        string error="";
        bool second, weaponPage, gamePage;
        public Preferences()
        {
            Text=Program.Product+"   ·   首选项";
            Program.Theme(this);
            FormBorderStyle=FormBorderStyle.FixedDialog;
            MaximizeBox=MinimizeBox=false;
            StartPosition=FormStartPosition.CenterParent;
            BackColor=Art.Canvas;
            AutoScaleMode=AutoScaleMode.None;
            DoubleBuffered=true;
            var bounds=Screen.FromPoint(Cursor.Position).WorkingArea;
            using(var g=Graphics.FromHwnd(IntPtr.Zero))
                scale=Math.Min(g.DpiX/96f,Math.Min((bounds.Width-32)/844f,(bounds.Height-72)/512f));
            ClientSize=new Size(P(844),P(512));
            storeTab=Tab("存储位置","open",74,()=>Page(false));
            editTab=Tab("剪辑与输出","settings",119,()=>Page(true));
            weaponTab=Tab("武器标签","tag",164,()=>PageMode(false,true));
            modeTab=Tab("模式标签","modes",209,()=>ShowPage(false,false,true));
            analysisTab=Tab("导入分析","settings",254,()=>ShowPage(false,false,false,true));
            autoUpdates=Field(new CheckBox {Text="自动检查更新",UseVisualStyleBackColor=false,
                AccessibleDescription="启动时在后台检查，每 24 小时最多成功检查一次。"},
                null,"自动检查更新",28,301,152);
            autoPatches=Field(new CheckBox {Text="自动下载增量补丁",UseVisualStyleBackColor=false,
                AccessibleDescription="检查到适用的增量补丁时在后台下载，需要手动安装。"},
                null,"自动下载增量补丁",28,328,155);
            beta=Field(new CheckBox {Text="参与beta测试",UseVisualStyleBackColor=false,
                AccessibleDescription="同时接收正式版和预发布版。预发布版可能不稳定，取消后不会自动降级。"},
                null,"参与beta测试",28,355,155);
            var betaHint=new ToolTip {InitialDelay=300,AutoPopDelay=10000};
            betaHint.SetToolTip(beta,beta.AccessibleDescription);
            Disposed+=delegate{betaHint.Dispose();};
            autoUpdates.Height=autoPatches.Height=beta.Height=P(25);
            Controls.Add(new UpdateDialog.PatchHint(scale){Bounds=R(28,381,154,25),BackColor=Art.Panel,
                TextAlign=ContentAlignment.MiddleLeft});
            var check=Tab("检查更新","update",407,()=>{
                if(beta.Checked==initialBeta) UpdateDialog.Check(this,scale);
                else {
                    Commit();
                    checkAfterSave=DialogResult==DialogResult.OK;
                }
            });
            check.Height=P(35);
            device=Choice(137,new[]{"正在读取设备…"},"导入分析设备",true);
            device.AccessibleDescription="仅影响保存后启动的离线分析。";
            device.Enabled=false;
            device.SelectedIndex=0;
            work=Folder(118,"新工程保存位置");
            media=Folder(193,"素材库默认目录");
            archive=Field(new CheckBox{Text="自动归档分析用的原录像",UseVisualStyleBackColor=false},
                storage,"自动归档分析用的原录像",220,236,212);
            archive.BackColor=Art.Canvas;
            index=Folder(299,"素材库索引与标签");
            reserve=Number(372,0,1024,1,0,"磁盘空间红线（GB）",storage);
            reserve.AccessibleDescription="可用空间低于红线时警告并停止写入新内容。设为 0 关闭。";
            gap=Number(106,0.5m,12,0.5m,1,"默认连杀最大间隔（秒）");
            music=Number(149,0,100,1,0,"音乐音量（%）");
            game=Number(192,0,100,1,0,"游戏原声音量（%）");
            fade=Number(235,0,10,.05m,2,"首尾淡化（秒）");
            resolution=Choice(289,new[]{"480p","720p","1080p"},"默认导出分辨率");
            fps=Choice(332,new[]{"30 fps","60 fps"},"默认导出帧率");
            mask=Choice(375,new[]{"智能遮挡","严格遮挡","关闭遮挡"},"敌方名字");
            for(int i=0;i<Settings.Presets.Length;i++){
                string name=Settings.Presets[i];
                var box=Field(new CheckBox{Text=name,UseVisualStyleBackColor=false},weapons,
                    name,232+144*(i%2),133+32*(i/2),138);
                presets.Add(box);
            }
            customName=Field(new TextBox{BorderStyle=BorderStyle.None},weapons,"自定义武器名称",558,138,176);
            customName.KeyDown+=delegate(object sender,KeyEventArgs e){
                if(e.KeyCode==Keys.Enter){e.SuppressKeyPress=true;AddWeapon();}
            };
            weapons.Add(ButtonAt("添加",750,129,66,37,AddWeapon));
            custom=Field(new CheckedListBox{CheckOnClick=true,IntegralHeight=false,BorderStyle=BorderStyle.None,
                HorizontalScrollbar=true},weapons,"自定义武器标签",551,178,259);
            custom.Height=P(176);
            removeWeapon=ButtonAt("删除选中项",698,373,118,38,RemoveWeapon);
            weapons.Add(removeWeapon);
            custom.SelectedIndexChanged+=delegate{removeWeapon.Enabled=custom.SelectedIndex>=0;};
            weapons.Add(ButtonAt("全选",220,373,75,38,()=>SelectWeapons(true)));
            weapons.Add(ButtonAt("全不选",302,373,82,38,()=>SelectWeapons(false)));
            weapons.Add(ButtonAt("恢复默认勾选",391,373,132,38,()=>{
                SelectWeapons(false);
                foreach(var b in presets)b.Checked=true;
            }));
            for(int i=0;i<Settings.GameModes.Length;i++){
                string name=Settings.GameModes[i];
                modeBoxes.Add(Field(new CheckBox{Text=name,UseVisualStyleBackColor=false},modes,
                    name,241+142*(i%4),147+50*(i/4),134));
            }
            modes.Add(ButtonAt("全选",220,263,75,38,()=>SelectModes(true)));
            modes.Add(ButtonAt("全不选",302,263,82,38,()=>SelectModes(false)));
            ButtonAt("恢复默认值",18,443,154,44,()=>{ Populate(new Settings()); error="点保存应用默认值，取消可放弃本次更改。"; Invalidate(); }).Quiet=true;
            CancelButton=ButtonAt("取消",594,443,108,44,()=>{DialogResult=DialogResult.Cancel;});
            AcceptButton=ButtonAt("保存",708,443,108,44,Commit);
            ((ActionButton)AcceptButton).Primary=true;
            version=Settings.Version();
            Populate(Settings.Load());
            initialBeta=beta.Checked;
            beta.CheckedChanged+=delegate{check.Text=beta.Checked==initialBeta?"检查更新":"保存并检查";};
            Page(false);
        }
        int P(int n) {return (int)Math.Round(n*scale);}
        Rectangle R(int x,int y,int w,int h) {return new Rectangle(P(x),P(y),P(w),P(h));}
        ActionButton Tab(string text,string glyph,int y,Action handler)
        {
            var button=ButtonAt(text,13,y,164,44,handler);
            button.Glyph=glyph;
            button.Quiet=true;
            return button;
        }
        ActionButton ButtonAt(string text,int x,int y,int w,int h,Action handler)
        {
            var c=new ActionButton {Text=text,Bounds=R(x,y,w,h),ScaleUnit=scale,TabIndex=Controls.Count,
                                    BackColor=x<190?Art.Panel:Art.Canvas};
            c.Click+=delegate{handler();};
            Controls.Add(c);
            return c;
        }
        T Field<T>(T c,List<Control> group,string name,int x,int y,int width) where T:Control
        {
            c.Bounds=R(x,y,width,32);
            c.TabIndex=Controls.Count;
            c.BackColor=Art.Panel;
            c.ForeColor=Art.Text;
            c.AccessibleName=name;
            c.Font=new Font("Microsoft YaHei UI",14*scale,GraphicsUnit.Pixel);
            c.GotFocus+=delegate{Invalidate();};
            c.LostFocus+=delegate{Invalidate();};
            Controls.Add(c);
            if(group!=null)group.Add(c);
            return c;
        }
        TextBox Folder(int y,string label)
        {
            var input=Field(new TextBox {BorderStyle=BorderStyle.None},storage,label,231,y+10,476);
            storage.Add(ButtonAt("浏览…",728,y-2,90,45,()=>{
                using(var picker=new FolderBrowserDialog{Description=label,ShowNewFolderButton=true})
                {
                    if(Directory.Exists(input.Text))picker.SelectedPath=input.Text;
                    if(picker.ShowDialog(this)==DialogResult.OK)input.Text=picker.SelectedPath;
                }
            }));
            return input;
        }
        NumericUpDown Number(int y,decimal min,decimal max,decimal inc,int decimals,string label,List<Control> group=null)
        {
            if(group==null)group=edit;
            var input=Field(new NumericUpDown{Minimum=min,Maximum=max,Increment=inc,DecimalPlaces=decimals,
                BorderStyle=BorderStyle.None,TextAlign=HorizontalAlignment.Center},group,label,695,y+8,68);
            // Leave the native edit and validation intact. The outer buttons
            // replace the compact Win32 spinner with two larger click targets.
            var editor=input.Controls.OfType<TextBox>().First();
            foreach(Control child in input.Controls) if(child!=editor) child.Visible=false;
            input.Width+=P(68)-editor.Width;
            input.Region=new Region(editor.Bounds);
            var less=ButtonAt("",642,y-1,40,40,input.DownButton);
            var more=ButtonAt("",776,y-1,40,40,input.UpButton);
            less.Glyph="minus"; more.Glyph="add";
            less.AccessibleName="减小"+label; more.AccessibleName="增加"+label;
            group.Add(less); group.Add(more);
            EventHandler state=delegate { less.Enabled=input.Value>input.Minimum; more.Enabled=input.Value<input.Maximum; };
            input.ValueChanged+=state;
            state(input,EventArgs.Empty);
            return input;
        }
        ComboBox Choice(int y,string[] values,string label,bool analysis=false)
        {
            var box=Field(new PreferenceChoice(scale),analysis?null:edit,label,analysis?232:535,y,analysis?572:270);
            box.Top=P(y)+(P(38)-box.Height)/2;
            box.Items.AddRange(values);
            box.DrawItem+=delegate(object unused,DrawItemEventArgs e){
                if(e.Index<0)return;
                bool picked=(e.State&DrawItemState.Selected)!=0 && box.DroppedDown;
                using(var b=new SolidBrush(picked?Art.Dark:Art.Panel))e.Graphics.FillRectangle(b,e.Bounds);
                var rect=e.Bounds;rect.X+=P(6);
                TextRenderer.DrawText(e.Graphics,box.Items[e.Index].ToString(),box.Font,rect,picked?Art.Blue:Art.Text,
                    TextFormatFlags.Left|TextFormatFlags.VerticalCenter|TextFormatFlags.NoPrefix|TextFormatFlags.EndEllipsis);
            };
            return box;
        }
        protected override async void OnShown(EventArgs e)
        {
            base.OnShown(e);
            try {
                var choices=await Task.Run(()=>AnalysisChoice.Read());
                if(IsDisposed || Disposing)return;
                devices=choices;
                device.Items.Clear();
                device.Items.AddRange(devices.Select(d=>d.name).ToArray());
                device.SelectedIndex=AnalysisChoice.Resolve(devices,savedDevice);
                device.Enabled=true;
            } catch {
                if(IsDisposed || Disposing)return;
                devices=null;
                device.Items.Clear();
                device.Items.Add("未能读取设备，保留原设置。请重新打开首选项。");
                device.SelectedIndex=0;
            }
        }
        void AddWeapon()
        {
            string name=customName.Text.Trim();
            if(!Settings.ValidLabel(name))error="请填写 1 至 32 字的有效名称，避开筛选项名称。";
            else if(Settings.Presets.Contains(name)||custom.Items.Contains(name))error="已有同名标签，请直接勾选。";
            else if(custom.Items.Count>=64)error="最多可添加 64 个自定义标签。";
            else {
                custom.SelectedIndex=custom.Items.Add(name,true);
                customName.Clear();
                error="";
            }
            customName.Focus();
            Invalidate();
        }
        void RemoveWeapon()
        {
            if(custom.SelectedIndex<0)return;
            custom.Items.RemoveAt(custom.SelectedIndex);
            custom.ClearSelected();
            removeWeapon.Enabled=false;
            error="";
            Invalidate();
        }
        void SelectWeapons(bool value)
        {
            foreach(var b in presets)b.Checked=value;
            for(int i=0;i<custom.Items.Count;i++)custom.SetItemChecked(i,value);
            error="";
            Invalidate();
        }
        void Page(bool choose){PageMode(choose,false);}
        void PageMode(bool choose,bool labels){ShowPage(choose,labels,false);}
        void SelectModes(bool value)
        {
            foreach(var b in modeBoxes)b.Checked=value;
        }
        void ShowPage(bool choose,bool labels,bool gameModes,bool analysis=false)
        {
            second=choose;weaponPage=labels;gamePage=gameModes;
            storeTab.Selected=!choose&&!labels&&!gameModes&&!analysis;
            analysisTab.Selected=analysis;
            device.Visible=analysis;
            editTab.Selected=choose; weaponTab.Selected=labels; modeTab.Selected=gameModes;
            foreach(var c in storage)c.Visible=storeTab.Selected;
            foreach(var c in edit)c.Visible=choose;
            foreach(var c in weapons)c.Visible=labels;
            foreach(var c in modes)c.Visible=gameModes;
            error="";
            Invalidate(true);
        }
        void Populate(Settings p)
        {
            work.Text=p.workspace; media.Text=p.sharedFolder; index.Text=p.sharedIndex;
            archive.Checked=p.autoArchive;
            savedDevice=p.analysisDevice;
            if(devices!=null)device.SelectedIndex=AnalysisChoice.Resolve(devices,savedDevice);
            reserve.Value=p.diskReserveGB;
            autoUpdates.Checked=p.autoCheckUpdates==true;
            autoPatches.Checked=p.autoDownloadPatches==true;
            beta.Checked=p.participateInBeta;
            gap.Value=p.gap; music.Value=p.musicGain*100; game.Value=p.gameGain*100; fade.Value=p.fade;
            resolution.SelectedIndex=Array.IndexOf(new[]{480,720,1080},p.renderResolution);
            fps.SelectedIndex=p.renderFps==60?1:0;
            mask.SelectedIndex=p.mask=="strict"?1:p.mask=="off"?2:0;
            foreach(var b in presets)b.Checked=p.enabledWeapons.Contains(b.Text);
            foreach(var b in modeBoxes)b.Checked=p.enabledModes.Contains(b.Text);
            custom.Items.Clear();
            foreach(string name in p.customWeapons)custom.Items.Add(name,p.enabledWeapons.Contains(name));
            customName.Clear();
            removeWeapon.Enabled=false;
        }
        void Commit()
        {
            try {
                if(reserve.Value!=Decimal.Truncate(reserve.Value))
                    throw new IOException("磁盘空间红线须为 0 至 1024 之间的整数。");
                if(devices!=null && (device.SelectedIndex<0 || device.SelectedIndex>=devices.Length))
                    throw new IOException("请选择可用的导入分析设备。");
                var p=new Settings {workspace=work.Text,sharedFolder=media.Text,sharedIndex=index.Text,autoArchive=archive.Checked,
                    analysisDevice=devices==null?savedDevice:devices[device.SelectedIndex].id,
                    autoCheckUpdates=autoUpdates.Checked,autoDownloadPatches=autoPatches.Checked,diskReserveGB=(int)reserve.Value,
                    participateInBeta=beta.Checked,
                    customWeapons=custom.Items.Cast<string>().ToArray(),
                    enabledModes=modeBoxes.Where(b=>b.Checked).Select(b=>b.Text).ToArray(),
                    enabledWeapons=presets.Where(b=>b.Checked).Select(b=>b.Text)
                        .Concat(custom.CheckedItems.Cast<string>()).ToArray(),
                    gap=gap.Value,gameGain=game.Value/100,musicGain=music.Value/100,fade=fade.Value,
                    mask=new[]{"smart","strict","off"}[mask.SelectedIndex],
                    renderResolution=new[]{480,720,1080}[resolution.SelectedIndex],renderFps=fps.SelectedIndex==1?60:30};
                p.Save(version);
                if(initialBeta!=p.participateInBeta) UpdateDialog.ChannelChanged(p.participateInBeta);
                DialogResult=DialogResult.OK;
            }catch(DiskSpaceException e){
                MessageBox.Show(this,e.Message,Program.Product,MessageBoxButtons.OK,MessageBoxIcon.Warning);
            }catch(Exception e){error=e.Message;Invalidate();}
        }
        protected override void OnPaint(PaintEventArgs e)
        {
            var g=e.Graphics;
            Art.Prepare(g,scale);
            using (var brush=new SolidBrush(Art.Panel))g.FillRectangle(brush,0,0,190,512);
            using (var pen=new Pen(Art.Border)){g.DrawLine(pen,190,0,190,512);g.DrawLine(pen,220,427,816,427);}
            Art.Label(g,"首选项",24,25,148,40,23,Art.Text,true);
            Art.Label(g,analysisTab.Selected?"导入分析":gamePage?"模式标签":weaponPage?"武器标签":second?"剪辑与输出":"存储位置",219,24,590,36,21,Art.Text,true);
            Art.Label(g,analysisTab.Selected?"仅影响保存后启动的离线分析。正在进行的任务和实时录制不受影响。":
                gamePage?"勾选的标签会出现在「模式待确认」中。取消勾选不会更改已有标注，仍可用于筛选。":
                weaponPage?"勾选的标签会出现在「武器待确认」中。取消勾选或删除后，已有标注仍可筛选。":
                second?"连杀间隔适用于跟随首选项的工程。音量和淡化用于新建工程。":
                "更改目录不会移动已有文件。搬迁数据前，请确认迁移工具支持当前版本。",220,59,598,24,13,Art.Subtle);
            if(analysisTab.Selected){
                Art.Label(g,"导入分析设备",220,102,596,26,14,Art.Text,true);
                Art.Field(g,220,137,596,38,device);
                Art.Label(g,"默认使用 GPU 0。所选显卡不可用时，改用 CPU 分析。",220,184,596,24,13,Art.Subtle);
            }else if(gamePage){
                Art.Label(g,"可选模式",220,93,294,26,14,Art.Text,true);
                Art.Box(g,220,129,596,118,7,Art.Panel,Art.Border);
                Art.Label(g,"默认全部启用。",397,263,400,38,13,Art.Subtle);
                Art.Label(g,"每局选择一个模式。没有局号的片段可单独标记。",220,335,590,28,14,Art.Text);
            }else if(weaponPage){
                Art.Label(g,"常用类别与旧版标签",220,93,294,26,14,Art.Text,true);
                Art.Label(g,"自定义标签",545,93,141,26,14,Art.Text,true);
                Art.Label(g,custom.Items.Count+" / 64",690,93,126,26,13,Art.Subtle,false,StringAlignment.Far);
                Art.Box(g,220,129,303,233,7,Art.Panel,Art.Border);
                Art.Field(g,545,129,198,37,customName);
                Art.Box(g,545,171,271,191,7,Art.Panel,Art.Border);
                Art.Label(g,"新标签自动勾选",545,373,149,38,12,Art.Subtle);
            }else if(second){
                var labels=new[]{"默认连杀最大间隔（秒）","音乐音量（%）","游戏原声音量（%）","首尾淡化（秒）","默认导出分辨率","默认导出帧率","敌方名字"};
                var rows=new[]{106,149,192,235,289,332,375};
                var inputs=new Control[]{gap,music,game,fade,resolution,fps,mask};
                for(int i=0;i<rows.Length;i++){
                    Art.Label(g,labels[i],220,rows[i],290,38,14,Art.Text);
                    Art.Field(g,i<4?687:523,rows[i],i<4?84:293,38,inputs[i]);
                }
                using(var line=new Pen(Art.Border,1/scale))g.DrawLine(line,220,281,816,281);
            }else{
                var labels=new[]{"新工程保存位置","素材库默认目录","素材库索引与标签"};
                var inputs=new[]{work,media,index};
                var rows=new[]{118,193,299};
                for(int i=0;i<3;i++){
                    int y=rows[i];
                    Art.Label(g,labels[i],220,y-27,590,23,14,Art.Text,true);
                    Art.Field(g,220,y,498,40,inputs[i]);
                }
                Art.Label(g,"开启时复制到此目录，关闭时只引用原文件。",432,236,384,32,12,Art.Subtle);
                Art.Label(g,"更换位置将切换索引。原索引不会移动，切回原位置可继续使用。",220,341,598,21,12,Art.Subtle);
                Art.Label(g,"磁盘空间红线（GB）",220,368,412,23,14,Art.Text,true);
                Art.Label(g,"可用空间低于红线时警告并停止写入新内容。设为 0 关闭。",220,392,412,22,12,Art.Subtle);
                Art.Field(g,687,372,84,38,reserve);
            }
            if(error.Length>0)Art.Label(g,error,219,443,367,41,12,Color.FromArgb(255,193,120));
        }
        public static bool Edit(IWin32Window owner)
        {
            using(var f=new Preferences()){
                if(f.ShowDialog(owner)!=DialogResult.OK)return false;
                if(f.checkAfterSave)UpdateDialog.Check(owner,f.scale);
                return true;
            }
        }
    }
}
