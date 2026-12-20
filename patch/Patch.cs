using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Win32;
using Microsoft.Win32.SafeHandles;

[assembly: AssemblyProduct("S3 Studio 2")]
[assembly: AssemblyTitle("S3 Studio 2 增量更新")]

internal static partial class Patch
{
    const string Host = "S3Studio2.exe";
#if PATCH_TEST
    // The test program can only see a sibling fixture. No profile or registry access.
    static readonly string Root = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "install");
    static readonly string VersionFile = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "version");
    const string Running = @"Local\S3Studio2PatchTestRunning";
    static string Version() { return File.ReadAllText(VersionFile); }
    static void Register(string value) { File.WriteAllText(VersionFile, value); }
#else
    static readonly string Root = Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), @"Programs\S3Studio2");
    const string Running = @"Local\S3Studio2Running";
    const string Uninstall = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\S3Studio2";

    static RegistryKey Registration(bool writable)
    {
        RegistryKey key;
        using (var user = RegistryKey.OpenBaseKey(RegistryHive.CurrentUser, RegistryView.Registry64))
            key = user.OpenSubKey(Uninstall, writable);
        if (key == null) throw WrongVersion();
        if (!String.Equals(key.GetValue("InstallLocation") as string, Root, StringComparison.OrdinalIgnoreCase)
            || (string)key.GetValue("DisplayName") != "S3 Studio 2")
        {
            key.Dispose();
            throw WrongVersion();
        }
        return key;
    }
    static string Version()
    {
        using (var key = Registration(false)) return key.GetValue("DisplayVersion") as string;
    }
    static void Register(string value)
    {
        using (var key = Registration(true)) key.SetValue("DisplayVersion", value, RegistryValueKind.String);
    }
#endif

    sealed class Failure : Exception
    {
        public readonly int Code;
        public Failure(int code, string message) : base(message) { Code = code; }
    }

    static Failure WrongVersion()
    {
        return new Failure(2, "请先安装 S3 Studio " + Before + " 轻量版或完整版，再运行此补丁。");
    }

    static void CheckIdle()
    {
        Mutex instance;
        if (Mutex.TryOpenExisting(Running, out instance))
        {
            instance.Dispose();
            throw new Failure(3, "请先关闭 S3 Studio 工程中心、工作台和 MCP 连接，然后重试。");
        }
    }

    static void CheckFolder(string path)
    {
        for (var dir = new DirectoryInfo(path); dir != null; dir = dir.Parent)
        {
            if (!dir.Exists || (dir.Attributes & FileAttributes.ReparsePoint) != 0)
                throw new Failure(4, "安装目录缺失或包含链接，无法安全更新。\n" + dir.FullName);
        }
    }

    [StructLayout(LayoutKind.Sequential)]
    struct FileInfoData
    {
        public uint Attributes, CreatedLow, CreatedHigh, AccessLow, AccessHigh,
                    WrittenLow, WrittenHigh, Volume, SizeHigh, SizeLow, Links, IndexHigh, IndexLow;
    }
    [DllImport("kernel32.dll", SetLastError = true)]
    static extern bool GetFileInformationByHandle(SafeFileHandle handle, out FileInfoData data);

    static string Hash(Stream stream)
    {
        using (var sha = new SHA256Cng())
            return BitConverter.ToString(sha.ComputeHash(stream)).Replace("-", "").ToLowerInvariant();
    }

    static void Verify(string path, string expected)
    {
        CheckFolder(Path.GetDirectoryName(path));
        try
        {
            if ((File.GetAttributes(path) & (FileAttributes.Directory | FileAttributes.ReparsePoint)) == 0)
                using (var stream = File.OpenRead(path))
                {
                    FileInfoData info;
                    if (GetFileInformationByHandle(stream.SafeFileHandle, out info) &&
                        info.Links == 1 && Hash(stream) == expected) return;
                }
        }
        catch (FileNotFoundException) { }
        throw new Failure(4, "文件缺失、已修改或含有链接。请恢复原版文件后重试。\n" + path);
    }

    sealed class Entry
    {
        public string PathName, OldHash, NewHash, Staged, Backup;
        public bool Saved, Installed;

        public void CheckOriginal()
        {
            if (OldHash != "-") { Verify(PathName, OldHash); return; }
            CheckFolder(Path.GetDirectoryName(PathName));
            try { File.GetAttributes(PathName); }
            catch (FileNotFoundException) { return; }
            throw new Failure(4, "新增文件与本地文件冲突。\n" + PathName);
        }

        public void Save()
        {
            CheckOriginal();
            if (OldHash == "-") return;
            CheckFolder(Path.GetDirectoryName(Backup));
            File.Move(PathName, Backup);
            Saved = true;
            Verify(Backup, OldHash);
        }

        public void Install()
        {
            CheckFolder(Path.GetDirectoryName(Staged));
            CheckFolder(Path.GetDirectoryName(PathName));
            File.Move(Staged, PathName);
            Installed = true;
            Verify(PathName, NewHash);
        }

        public void Undo()
        {
            if (!Saved && !Installed) return;
            CheckFolder(Path.GetDirectoryName(Backup));
            CheckFolder(Path.GetDirectoryName(PathName));
            if (Installed)
            {
                // Don't overwrite files outside the transaction during recovery.
                File.Move(PathName, Staged);
            }
            if (Saved)
            {
                File.Move(Backup, PathName);
                Verify(PathName, OldHash);
            }
        }
    }

    static void Prepare(string work, List<Entry> changes)
    {
        using (var stream = Assembly.GetExecutingAssembly().GetManifestResourceStream("changes"))
        {
            if (Hash(stream) != ResourceHash) throw new Failure(4, "补丁文件损坏，请重新下载。");
            stream.Position = 0;
            var seen = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            using (var zip = new ZipArchive(stream, ZipArchiveMode.Read))
            using (var index = new StreamReader(zip.GetEntry("index").Open()))
            {
                string line;
                for (int n = 0; (line = index.ReadLine()) != null; n++)
                {
                    var fields = line.Split('\t');
                    foreach (string part in fields[0].Split('/'))
                    {
                        if (part.Length == 0 || part == "." || part.EndsWith(".") || part.EndsWith(" ")
                            || part.IndexOfAny(Path.GetInvalidFileNameChars()) >= 0)
                            throw new InvalidDataException();
                    }
                    string path = Path.GetFullPath(Path.Combine(Root, fields[0]));
                    if (!path.StartsWith(Root + "\\", StringComparison.OrdinalIgnoreCase) || !seen.Add(path))
                        throw new InvalidDataException();
                    var file = new Entry {
                        PathName = path, OldHash = fields[1], NewHash = fields[2],
                        Staged = Path.Combine(work, "new" + n), Backup = Path.Combine(work, "old" + n)
                    };
                    file.CheckOriginal();
                    if (file.NewHash == "-") continue;
                    changes.Add(file);
                    using (var input = zip.GetEntry(n.ToString()).Open())
                    using (var output = File.Open(file.Staged, FileMode.CreateNew, FileAccess.Write))
                        input.CopyTo(output);
                    Verify(file.Staged, file.NewHash);
                }
            }
        }
        if (changes.Count == 0 || changes[0].PathName != Path.Combine(Root, Host) ||
            FileVersionInfo.GetVersionInfo(changes[0].Staged).ProductVersion != After)
            throw new InvalidDataException();
    }

    static void Apply()
    {
        CheckIdle();
        if (!Path.IsPathRooted(Root) || Version() != Before || !Directory.Exists(Root))
            throw WrongVersion();
        CheckFolder(Root);
        string work = Path.Combine(Root, ".patch-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(work);
        CheckFolder(work);
        var changes = new List<Entry>();
        string recovery = Path.Combine(work, "restore.tsv");
        bool keep = false, registering = false;
        try
        {
            Prepare(work, changes);
            // Keep a mapping with the originals in case manual recovery is needed.
            using (var log = new StreamWriter(File.Open(recovery, FileMode.CreateNew, FileAccess.Write),
                                              System.Text.Encoding.UTF8))
            {
                log.WriteLine("backup\tsha256\tdestination");
                foreach (var file in changes)
                    log.WriteLine(Path.GetFileName(file.Backup) + "\t" + file.OldHash + "\t" + file.PathName);
            }
            CheckIdle();
            if (Version() != Before) throw WrongVersion();
            // Remove the launcher first. Keep it unavailable until every other file is ready.
            var host = changes[0];
            host.Save();
            CheckIdle();
            for (int i = 1; i < changes.Count; i++)
            {
                changes[i].Save();
                changes[i].Install();
            }
            registering = true;
            Register(After);
            if (Version() != After) throw new IOException("无法更新卸载信息。");
#if PATCH_TEST
            // Simulate a scanner removing the staged launcher at the final commit.
            if (File.Exists(VersionFile + ".fault"))
            {
                File.Delete(VersionFile + ".fault");
                File.Delete(host.Staged);
            }
#endif
            host.Install();
        }
        catch (Exception error)
        {
            if (registering)
            {
                try { if (Version() != Before) Register(Before); }
                catch { keep = true; }
            }
            for (int i = changes.Count - 1; i >= 0; i--)
            {
                try { changes[i].Undo(); }
                catch { keep = true; }
            }
            if (keep) throw new Failure(6, "更新失败，未能完整还原。请保留备份目录。\n" + work + "\n" + error.Message);
            throw;
        }
        finally
        {
            if (!keep)
            {
                // Only remove files owned by this run. Never recursively delete an install tree.
                try
                {
                    CheckFolder(work);
                    foreach (var file in changes)
                    {
                        File.Delete(file.Staged);
                        File.Delete(file.Backup);
                    }
                    File.Delete(recovery);
                    Directory.Delete(work);
                }
                catch { /* Locked temporary files do not invalidate a verified update. */ }
            }
        }
    }

    [STAThread]
    static int Main(string[] args)
    {
        bool quiet = args.Length == 1 && String.Equals(args[0], "/S", StringComparison.OrdinalIgnoreCase);
        if (args.Length != 0 && !quiet) return 1;
        string message;
        int code = 0;
        try
        {
            bool first;
            using (var gate = new Mutex(false, Running + "Patch", out first))
            {
                if (!first) throw new Failure(3, "已有一个补丁正在运行。");
                Apply();
            }
            message = "S3 Studio 已更新至 " + After + "。现在可以启动应用。";
        }
        catch (Failure error) { message = error.Message; code = error.Code; }
        catch (Exception error) { message = "无法完成更新，请检查文件占用、磁盘空间和权限。\n" + error.Message; code = 5; }
        if (!quiet) MessageBox.Show(message, "S3 Studio " + After + " 增量更新",
            MessageBoxButtons.OK, code == 0 ? MessageBoxIcon.Information : MessageBoxIcon.Warning);
        return code;
    }
}
