using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using Microsoft.Win32.SafeHandles;

namespace S3Studio
{
    // One private, read-locked interpreter for the lifetime of a migration wizard.
    internal sealed class Worker : IDisposable
    {
        readonly string folder;
        readonly Dictionary<string, string> files = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        readonly List<FileStream> locks = new List<FileStream>();
        SafeFileHandle directory;
        bool disposed;

        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        static extern bool CreateDirectory(string path, IntPtr security);
        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        static extern SafeFileHandle CreateFile(string path, uint access, uint share, IntPtr security,
                                                uint disposition, uint flags, IntPtr template);

        static void CheckDirectory(string path)
        {
            if (path.StartsWith(@"\\") || !Path.IsPathRooted(path))
                throw new IOException("请使用本机临时目录。");
            for (var dir = new DirectoryInfo(path); dir != null; dir = dir.Parent)
                if (!dir.Exists || (dir.Attributes & FileAttributes.ReparsePoint) != 0)
                    throw new IOException("临时目录不可用或包含链接。");
        }

        static string Digest(Stream stream)
        {
            using (var sha = new SHA256Cng())
                return BitConverter.ToString(sha.ComputeHash(stream)).Replace("-", "").ToLowerInvariant();
        }

        internal Worker()
        {
            string temp = Path.GetFullPath(Path.GetTempPath());
            CheckDirectory(temp);
            folder = Path.Combine(temp, "S3M-" + Guid.NewGuid().ToString("N"));
            if (!CreateDirectory(folder, IntPtr.Zero))
                throw new IOException("无法创建独立的迁移临时目录。");
            try
            {
                // Retain a directory handle without delete sharing during extraction and execution.
                directory = CreateFile(folder, 0x80, 3, IntPtr.Zero, 3, 0x02200000, IntPtr.Zero);
                if (directory.IsInvalid) throw new IOException("无法保护迁移临时目录。");
                CheckDirectory(folder);
                using (var source = Assembly.GetExecutingAssembly().GetManifestResourceStream("S3Studio.Worker"))
                {
                    if (source == null || Digest(source) != Payload.SHA256)
                        throw new InvalidDataException("迁移工具资源损坏，请重新下载。");
                    source.Position = 0;
                    using (var zip = new ZipArchive(source, ZipArchiveMode.Read))
                    using (var index = new StreamReader(zip.GetEntry("sha256").Open()))
                    {
                        string line;
                        while ((line = index.ReadLine()) != null)
                        {
                            if (line.Length <= 66 || line.Substring(64, 2) != "  ") throw new InvalidDataException();
                            string name = line.Substring(66);
                            if (name != Path.GetFileName(name) || name.EndsWith(".") || name.EndsWith(" ")
                                || name.IndexOfAny(Path.GetInvalidFileNameChars()) >= 0)
                                throw new InvalidDataException();
                            string path = Path.Combine(folder, name);
                            string expected = line.Substring(0, 64);
                            using (var input = zip.GetEntry(name).Open())
                            using (var output = new FileStream(path, FileMode.CreateNew, FileAccess.Write, FileShare.None))
                            {
                                files.Add(path, expected);
                                input.CopyTo(output);
                            }
                            var verified = File.OpenRead(path);
                            locks.Add(verified);
                            if ((File.GetAttributes(path) & FileAttributes.ReparsePoint) != 0 || Digest(verified) != expected)
                                throw new InvalidDataException("迁移工具解压校验失败。");
                        }
                        if (files.Count + 1 != zip.Entries.Count ||
                            !files.ContainsKey(Path.Combine(folder, "python.exe")) ||
                            !files.ContainsKey(Path.Combine(folder, "migration.pyc")))
                            throw new InvalidDataException("迁移工具缺少运行文件。");
                    }
                }
            }
            catch
            {
                Dispose();
                throw;
            }
        }

        internal ProcessStartInfo StartInfo()
        {
            if (disposed) throw new ObjectDisposedException("Worker");
            CheckDirectory(folder);
            if (Directory.GetFileSystemEntries(folder).Length != files.Count)
                throw new IOException("迁移临时目录中出现其他文件，请重新打开工具。");
            var info = new ProcessStartInfo(Path.Combine(folder, "python.exe"), "-I -B -X utf8 migration.pyc")
            {
                CreateNoWindow = true,
                UseShellExecute = false,
                WorkingDirectory = folder,
                RedirectStandardInput = true,
                RedirectStandardOutput = true,
                RedirectStandardError = true,
                StandardOutputEncoding = new UTF8Encoding(false),
                StandardErrorEncoding = new UTF8Encoding(false)
            };
            // Keep the user's Studio profile. Do not resolve Python or DLLs via a developer's PATH.
            info.EnvironmentVariables["PATH"] = folder + ";" + Environment.SystemDirectory;
            return info;
        }

        public void Dispose()
        {
            if (disposed) return;
            disposed = true;
            foreach (var stream in locks) stream.Dispose();
            try
            {
                CheckDirectory(folder);
                foreach (var entry in files)
                {
                    try
                    {
                        if ((File.GetAttributes(entry.Key) & FileAttributes.ReparsePoint) != 0) continue;
                        using (var file = File.OpenRead(entry.Key))
                            if (Digest(file) != entry.Value) continue;
                        File.Delete(entry.Key);
                    }
                    catch (IOException) { }
                    catch (UnauthorizedAccessException) { }
                }
            }
            catch (IOException) { }
            catch (UnauthorizedAccessException) { }
            finally
            {
                if (directory != null) directory.Dispose();
            }
            // Never recurse, including after errors or if the caller left unrelated files.
            try { Directory.Delete(folder, false); }
            catch (IOException) { }
            catch (UnauthorizedAccessException) { }
        }
    }
}
