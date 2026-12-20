// Embedded by NSIS and run only from its private temporary directory.
// Paths travel in UTF-16 files, never as command-line tokens or shell commands.
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;
using System.Web.Script.Serialization;

internal static class SetupPaths
{
    static readonly string Root = AppDomain.CurrentDomain.BaseDirectory;
    static readonly string[] Keys = { "workspace", "sharedFolder", "sharedIndex" };
    static readonly string[] Labels = { "工程", "素材库", "索引" };
    static readonly JavaScriptSerializer Json = new JavaScriptSerializer();
    const int Limit = 256 * 1024;

    static bool Same(string a, string b)
    {
        return String.Equals(a, b, StringComparison.OrdinalIgnoreCase);
    }

    static bool Overlap(string a, string b)
    {
        return Same(a, b) || (a + "\\").StartsWith(b + "\\", StringComparison.OrdinalIgnoreCase)
                          || (b + "\\").StartsWith(a + "\\", StringComparison.OrdinalIgnoreCase);
    }

    static string Folder(string value)
    {
        string path = value.Replace('/', '\\').TrimEnd('\\');
        if (!Regex.IsMatch(path, @"^[a-zA-Z]:\\") ||
            path.Substring(3).Split('\\').Any(part => part.Length == 0 || part.EndsWith(".") ||
                part.EndsWith(" ") || part.IndexOfAny(Path.GetInvalidFileNameChars()) >= 0 ||
                Regex.IsMatch(part, @"^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(\.|$)", RegexOptions.IgnoreCase)))
            throw new IOException("请输入本机文件夹的完整路径，不能使用盘符根目录、相对路径或保留名称。");
        return Path.GetFullPath(path);
    }

    static bool HasFiles(string path)
    {
        return Directory.Exists(path) && Directory.EnumerateFileSystemEntries(path).Any();
    }

    // Never overwrite a preexisting file as a write probe.
    static void Writable(string path)
    {
        for (var dir = new DirectoryInfo(path); dir != null; dir = dir.Parent)
        {
            if (File.Exists(dir.FullName)) throw new IOException("路径中包含同名文件。" + dir.FullName);
            if (dir.Exists && (dir.Attributes & FileAttributes.ReparsePoint) != 0)
                throw new IOException("请选择实际文件夹，不能通过目录链接安装。" + dir.FullName);
        }
        Directory.CreateDirectory(path);
        using (new FileStream(Path.Combine(path, Guid.NewGuid().ToString("N") + ".tmp"),
            FileMode.CreateNew, FileAccess.Write, FileShare.None, 1, FileOptions.DeleteOnClose)) { }
    }

    static void CheckInstall(string target, bool upgrade, bool isolated)
    {
        if (target.Length > 150) throw new IOException("安装路径过长，请选择短一些的目录。");
        if (HasFiles(target))
        {
            bool marker = File.Exists(Path.Combine(target, "isolated.test"));
            if (marker != isolated || !(upgrade || isolated) ||
                !File.Exists(Path.Combine(target, "S3Studio2.exe")) ||
                !File.Exists(Path.Combine(target, "Uninstall.exe")))
                throw new IOException("安装目录中已有其他文件。请选择空文件夹，或使用原安装目录升级。");
        }
        else if (upgrade) throw new IOException("原安装目录不可用，请确认磁盘已连接。");
        Writable(target);
    }

    static byte[] ReadPreferences(string file)
    {
        if (!File.Exists(file)) return null;
        var info = new FileInfo(file);
        if (info.Length > Limit || (info.Attributes & FileAttributes.ReparsePoint) != 0)
            throw new IOException("无法安全读取首选项，原文件已保留。");
        return File.ReadAllBytes(file);
    }

    static void Save(string file, byte[] original, Dictionary<string,object> data)
    {
        string temp = Path.Combine(Path.GetDirectoryName(file), Guid.NewGuid().ToString("N") + ".tmp");
        byte[] output = Encoding.UTF8.GetBytes(Json.Serialize(data));
        if (output.Length > Limit) throw new IOException("首选项超过大小限制，原文件已保留。");
        using (var stream = new FileStream(temp, FileMode.CreateNew, FileAccess.Write, FileShare.None))
        {
            stream.Write(output, 0, output.Length);
            stream.Flush(true);
        }
        try
        {
            if (original == null) File.Move(temp, file);
            else
            {
                if (!original.SequenceEqual(ReadPreferences(file) ?? new byte[0]))
                    throw new IOException("首选项已发生变化，未覆盖原文件。");
                File.Replace(temp, file, null);
            }
        }
        finally { if (File.Exists(temp)) File.Delete(temp); }
    }

    static void Run(string action)
    {
        string[] args = File.ReadAllLines(Path.Combine(Root, "paths.txt"), Encoding.Unicode);
        if (args.Length != 7 || !(new[] {"init","check","save"}).Contains(action))
            throw new IOException("无法读取安装目录参数。");
        bool upgrade = args[0] == "upgrade", isolated = args[0] == "isolated";
        if (isolated)
        {
            if (action == "check") CheckInstall(Folder(args[3]), false, true);
            return;
        }
        if (!upgrade && args[0] != "new") throw new IOException("安装模式无效。");
        string profile = Folder(args[1]), home = Folder(args[2]);
        string file = Path.Combine(home, "Preferences.json");
        string[] current = {
            Path.Combine(profile, "Documents", "S3 Studio Projects"),
            Path.Combine(profile, "Videos", "S3 Studio Media"),
            Path.Combine(home, "Shared")
        };
        byte[] original = null;
        var data = new Dictionary<string,object>();
        try
        {
            original = ReadPreferences(file);
            if (original != null)
            {
                data = Json.Deserialize<Dictionary<string,object>>(
                    new UTF8Encoding(false, true).GetString(original).TrimStart('\uFEFF'));
                if (data == null) throw new IOException();
                for (int i=0; i<3; ++i)
                {
                    object value;
                    if (data.TryGetValue(Keys[i], out value)) current[i] = Folder(value as string ?? "");
                }
            }
        }
        catch
        {
            // An upgrade must never rewrite preferences, even if they cannot be read.
            if (!upgrade) throw new IOException("首选项无法读取，未改动原文件。请检查 " + file);
            current = new[] { "保留原设置", "保留原设置", "保留原设置" };
        }
        if (action == "init")
        {
            var result = new List<string> { "[Paths]" };
            for (int i=0; i<3; ++i)
            {
                result.Add(Keys[i] + "=" + current[i]);
                if (upgrade || HasFiles(current[i])) result.Add(Keys[i] + "Locked=1");
            }
            File.WriteAllLines(Path.Combine(Root, "defaults.ini"), result, Encoding.Unicode);
            return;
        }
        string install = Folder(args[3]);
        if (Overlap(install, home)) throw new IOException("安装位置与用户配置目录不能互相包含。");
        if (upgrade)
        {
            if (action == "check") CheckInstall(install, true, false);
            return;
        }
        string[] paths = args.Skip(4).Select(Folder).ToArray();
        for (int i=0; i<3; ++i)
        {
            if (Overlap(install, paths[i]) || paths.Take(i).Any(p => Overlap(p, paths[i])))
                throw new IOException("安装、工程、素材库与索引需要独立的目录，不能相同或互相包含。");
            bool changed = !Same(paths[i], current[i]);
            if (changed && HasFiles(current[i]))
                throw new IOException("原" + Labels[i] + "目录已有数据。请使用独立的「迁移工具」。");
            if (changed && HasFiles(paths[i]))
                throw new IOException(Labels[i] + "目录中已有数据，请选择空文件夹。");
            data[Keys[i]] = paths[i];
        }
        if (action == "check") CheckInstall(install, false, false);
        foreach (string path in paths) Writable(path);
        Writable(home);
        if (action == "save") Save(file, original, data);
    }

    static int Main(string[] args)
    {
        try { Run(args.Single()); return 0; }
        catch (Exception e)
        {
            File.WriteAllText(Path.Combine(Root, "error.ini"), "[Paths]\r\nError=" +
                e.Message.Replace('\r', ' ').Replace('\n', ' '), Encoding.Unicode);
            return 1;
        }
    }
}
