// Compile with the native host sources and /main:S3Studio.UpdateChoiceTests.
// S3STUDIO2_HOME must point to an empty temporary folder named S3Choice-*.
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Threading;
using System.Windows.Forms;

namespace S3Studio
{
    internal static class UpdateChoiceTests
    {
        static void Require(bool ok)
        {
            if (!ok) throw new Exception("Update choice assertion failed.");
        }

        static UpdateDialog Dialog(Settings choices)
        {
            return (UpdateDialog)Activator.CreateInstance(typeof(UpdateDialog),
                BindingFlags.Instance | BindingFlags.NonPublic, null, new object[] { 1f, null, choices }, null);
        }

        static void CheckHint(Form form)
        {
            var hint = form.Controls.OfType<UpdateDialog.PatchHint>().Single();
            Require(hint.Text == "什么是增量补丁？" && hint.TabStop &&
                hint.AccessibleDescription.Contains("手动安装") && hint.AccessibleDescription.Contains("发布页"));
            Require(!form.Controls.OfType<Button>().Any(b => b.Text == hint.Text));
            Require(form.ClientRectangle.Contains(hint.Bounds));
            foreach (Control control in form.Controls)
                Require(control == hint || !control.Bounds.IntersectsWith(hint.Bounds));
        }

        static void CheckDialog(Settings settings, bool check, bool download)
        {
            using (var dialog = Dialog(settings))
            {
                CheckHint(dialog);
                var options = dialog.Controls.OfType<CheckBox>().ToArray();
                Require(options.Length == 2 && options[0].Checked == check && options[1].Checked == download);
            }
        }

        static void WaitFor(Func<bool> done)
        {
            for (int i = 0; !done() && i < 300; i++)
            {
                Application.DoEvents();
                Thread.Sleep(10);
            }
            Require(done());
        }

        static void CheckBetaPreference(string file)
        {
            const BindingFlags flags = BindingFlags.NonPublic | BindingFlags.Instance;
            Func<Preferences,CheckBox> option = prefs =>
                prefs.Controls.OfType<CheckBox>().Single(c => c.Text == "参与beta测试");
            using (var prefs = new Preferences())
            {
                var beta = option(prefs);
                Require(!beta.Checked && prefs.ClientRectangle.Contains(beta.Bounds));
                foreach (Control other in prefs.Controls)
                    Require(other == beta || !beta.Bounds.IntersectsWith(other.Bounds));
                beta.Checked = true;
                Require(prefs.Controls.OfType<Button>().Any(c => c.Text == "保存并检查"));
            }
            Require(!Settings.Load().participateInBeta);
            using (var prefs = new Preferences())
            {
                option(prefs).Checked = true;
                var check = prefs.Controls.OfType<Button>().Single(c => c.Text == "保存并检查");
                typeof(Button).GetMethod("OnClick", flags).Invoke(check, new object[] { EventArgs.Empty });
                Require(prefs.DialogResult == DialogResult.OK);
                Require((bool)typeof(Preferences).GetField("checkAfterSave", flags).GetValue(prefs));
            }
            var saved = Settings.Load();
            Require(saved.participateInBeta && !saved.NeedsUpdateChoice());
            Settings.RememberUpdates(true, Settings.Version(), true);
            Require(Settings.Load().participateInBeta);
            using (var prefs = new Preferences())
            {
                Require(option(prefs).Checked);
                option(prefs).Checked = false;
                typeof(Preferences).GetMethod("Commit", flags).Invoke(prefs, null);
                Require(prefs.DialogResult == DialogResult.OK);
            }
            Require(!Settings.Load().participateInBeta);
            Require(Program.Read<Dictionary<string,object>>(file).ContainsKey("unknown"));
            Console.WriteLine("PASS beta is off by default, cancel, save and check, preserve settings, opt out.");
        }

        // The only payload is a tiny pre-verified fixture. Lock the cache first
        // so cancellation and resuming in a different window are deterministic.
        static void CheckTransfer(string home)
        {
            const BindingFlags flags = BindingFlags.NonPublic | BindingFlags.Instance;
            var current = new Version(Assembly.GetExecutingAssembly().GetName().Version.ToString(3));
            var target = new Version(9, 0, 0);
            string name = "S3Studio-9.0.0-Patch-from-" + current + "-Windows-x64.exe";
            var asset = new PatchDownload.Asset {
                name = name, size = 3, state = "uploaded",
                browser_download_url = "https://github.com/STEAVETM/S3Studio/releases/download/v9.0.0/" + name,
                digest = "sha256:ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
            };
            var feed = new UpdateFeed();
            var patch = PatchDownload.Select(current, target, "v9.0.0", new[] { asset });
            Require(patch != null);
            typeof(UpdateFeed).GetProperty("Latest").SetValue(feed, target, null);
            typeof(UpdateFeed).GetProperty("Patch").SetValue(feed, patch, null);
            Action<UpdateDialog> show = d => typeof(UpdateDialog).GetMethod("ShowResult", flags)
                .Invoke(d, new object[] { feed, null });
            Func<UpdateDialog,Button> button = d => (Button)typeof(UpdateDialog).GetField("patchButton", flags).GetValue(d);
            Action<Button> click = b => typeof(Button).GetMethod("OnClick", flags).Invoke(b, new object[] { EventArgs.Empty });
            var folder = Directory.CreateDirectory(Path.Combine(home, "Updates"));
            string path = Path.Combine(folder.FullName, name);
            File.WriteAllBytes(path, new byte[] { 97, 98, 99 });
            Settings.RememberUpdates(true, Settings.Version(), false);
            using (var dialog = Dialog(null))
            {
                show(dialog);
                var control = button(dialog);
                Require(control.Text == "下载增量补丁");
                using (File.Open(path + ".lock", FileMode.CreateNew, FileAccess.Write, FileShare.None))
                {
                    click(control);
                    Require(control.Text == "取消下载");
                    click(control);
                    WaitFor(() => control.Text == "重试下载");
                }
                File.Delete(path + ".lock");
                click(control);
                WaitFor(() => control.Text == "在文件夹中显示");
            }
            var other = new UpdateFeed();
            typeof(UpdateFeed).GetProperty("Latest").SetValue(other, target, null);
            typeof(UpdateFeed).GetProperty("Patch").SetValue(other, patch, null);
            feed = other;
            Settings.RememberUpdates(true, Settings.Version(), true);
            using (var editor = Dialog(null))
            {
                using (File.Open(path + ".lock", FileMode.CreateNew, FileAccess.Write, FileShare.None))
                {
                    using (var centre = Dialog(null))
                    {
                        show(centre);
                        Require(button(centre).Text == "取消下载");
                    }
                    show(editor);
                    Require(button(editor).Text == "取消下载");
                }
                File.Delete(path + ".lock");
                WaitFor(() => button(editor).Text == "在文件夹中显示");
            }
            var settings = Settings.Load();
            settings.participateInBeta = true;
            settings.Save(Settings.Version());
            feed = new UpdateFeed();
            typeof(UpdateFeed).GetProperty("Latest").SetValue(feed, target, null);
            typeof(UpdateFeed).GetProperty("Patch").SetValue(feed, patch, null);
            typeof(UpdateFeed).GetProperty("IncludesPrereleases").SetValue(feed, true, null);
            typeof(UpdateFeed).GetProperty("IsPrerelease").SetValue(feed, true, null);
            using (var editor = Dialog(null))
            using (File.Open(path + ".lock", FileMode.CreateNew, FileAccess.Write, FileShare.None))
            {
                show(editor);
                Require(button(editor).Text == "取消下载");
                Require(editor.Controls.OfType<Label>().Any(c => c.Text.StartsWith("预发布版")));
                typeof(UpdateFeed).GetProperty("RequiredSince").SetValue(feed, new Version(2,1,2), null);
                using (var notice = Dialog(null))
                {
                    show(notice);
                    Require(notice.Controls.OfType<Label>().Any(c => c.Text.Contains("正式版 2.1.2 包含必要修复")));
                    Require(!notice.Controls.OfType<Label>().Any(c => c.Text.StartsWith("必要更新")));
                }
                settings.participateInBeta = false;
                settings.Save(Settings.Version());
                UpdateDialog.ChannelChanged(false);
                WaitFor(() => button(editor).Text == "重试下载");
                using (var stale = Dialog(null))
                {
                    show(stale);
                    Require(stale.Controls.OfType<Label>().Any(c => c.Text.Contains("已退出 beta 测试")));
                    Require(button(stale).Text == "下载增量补丁");
                }
            }
            File.Delete(path + ".lock");
            Console.WriteLine("PASS offline download opt-in, manual click, cancellation, retry and verified cache across dialogs.");
        }

        [STAThread]
        static int Main()
        {
            try
            {
                string home = Environment.GetEnvironmentVariable("S3STUDIO2_HOME");
                Require(home == Program.Home && Path.GetFileName(home).StartsWith("S3Choice-")
                    && Directory.Exists(home) && !Directory.EnumerateFileSystemEntries(home).Any());
                string file = Path.Combine(home, "Preferences.json");
                Application.EnableVisualStyles();
                Application.SetCompatibleTextRenderingDefault(false);
                var first = Settings.Load();
                Require(first.NeedsUpdateChoice() && !first.participateInBeta);
                CheckDialog(first, false, false);
                using (var manual = Dialog(null)) CheckHint(manual);
                using (var prefs = new Preferences()) CheckHint(prefs);
                Require(!File.Exists(file));
                foreach (bool enabled in new[] { false, true })
                {
                    Program.Write(file, new { autoCheckUpdates = enabled, diskReserveGB = 0,
                        unknown = new { name = "保留" }, autoArchive = false }, true);
                    var legacy = Settings.Load();
                    Require(legacy.NeedsUpdateChoice() && !legacy.autoDownloadPatches.HasValue);
                    CheckDialog(legacy, enabled, false);
                    string stale = Settings.Version();
                    Settings.RememberUpdates(enabled, stale, false);
                    Require(!Settings.Load().NeedsUpdateChoice() && Settings.Load().autoDownloadPatches == false);
                    bool blocked = false;
                    try { Settings.RememberUpdates(!enabled, stale, true); }
                    catch (IOException) { blocked = true; }
                    Require(blocked);
                    Settings.RememberUpdates(enabled, Settings.Version(), true);
                    var saved = Settings.Load();
                    Require(!saved.NeedsUpdateChoice() && saved.autoCheckUpdates == enabled
                            && saved.autoDownloadPatches == true && !saved.autoArchive);
                    CheckDialog(saved, enabled, true);
                    saved.Save(Settings.Version());
                    Require(Program.Read<Dictionary<string,object>>(file).ContainsKey("unknown"));
                    using (var prefs = new Preferences())
                        Require(prefs.Controls.OfType<CheckBox>().Single(c => c.Text == "自动下载增量补丁").Checked);
                }
                CheckBetaPreference(file);
                CheckTransfer(home);
                File.WriteAllText(file, "{\"autoDownloadPatches\":\"true\",\"autoCheckUpdates\":1,\"participateInBeta\":\"true\"}");
                Require(!Settings.Load().participateInBeta);
                Require(Settings.Load().NeedsUpdateChoice() && Settings.Load().autoDownloadPatches == null);
                Console.WriteLine("PASS new, inherited, declined and accepted choices, stale writes, unknown fields, three local hints.");
                return 0;
            }
            catch (Exception e) { Console.Error.WriteLine(e); return 1; }
        }
    }
}
