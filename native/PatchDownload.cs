using System;
using System.IO;
using System.Net;
using System.Net.Http;
using System.Runtime.InteropServices;
using System.Runtime.Serialization;
using System.Security.Cryptography;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
using Microsoft.Win32.SafeHandles;

namespace S3Studio
{
    // Download only. Opening the release page and running a verified package are separate user decisions.
    internal sealed class PatchDownload
    {
        [DataContract]
        internal sealed class Asset
        {
            [DataMember] public string name { get; set; }
            [DataMember] public string browser_download_url { get; set; }
            [DataMember] public string state { get; set; }
            [DataMember] public object size { get; set; }
            [DataMember] public string digest { get; set; }
        }

        public string Name { get; private set; }
        public long Size { get; private set; }
        string expected;
        Uri source;
        PatchDownload() { }

        // The file name enumerates exact baselines. Never infer an inclusive range.
        static bool Supports(string name, Version current, Version target)
        {
            string prefix = "S3Studio-" + target.ToString(3) + "-Patch-from-";
            const string suffix = "-Windows-x64.exe";
            if (name == null || name.Length > 180 || name.Length <= prefix.Length + suffix.Length ||
                !name.StartsWith(prefix, StringComparison.Ordinal) || !name.EndsWith(suffix, StringComparison.Ordinal))
                return false;
            var versions = name.Substring(prefix.Length, name.Length - prefix.Length - suffix.Length);
            Version previous = null;
            bool found = false;
            foreach (var item in versions.Split(new[] { "-or-" }, StringSplitOptions.None))
            {
                Version v;
                if (!Version.TryParse(item, out v) || v.Build < 0 || item != v.ToString(3) ||
                    v >= target || (previous != null && v <= previous)) return false;
                if (item == current.ToString(3)) found = true;
                previous = v;
            }
            return found;
        }

        internal static PatchDownload Select(Version current, Version target, string tag, Asset[] assets)
        {
            if (assets == null || target <= current || current.Build < 0 || target.Build < 0 ||
                (tag != target.ToString(3) && tag != "v" + target.ToString(3) && tag != "V" + target.ToString(3)))
                return null;
            Asset match = null;
            foreach (var asset in assets)
            {
                if (asset == null || !Supports(asset.name, current, target)) continue;
                if (match != null) return null;
                match = asset;
            }
            if (match == null) return null;
            string name = match.name;
            string canonical = "https://github.com/STEAVETM/S3Studio/releases/download/" + tag + "/" + name;
            if (match.browser_download_url != canonical || match.state != "uploaded" ||
                !(match.size is int || match.size is long) ||
                !Regex.IsMatch(match.digest ?? "", @"\Asha256:[A-Fa-f0-9]{64}\z")) return null;
            long size = Convert.ToInt64(match.size);
            if (size < 1 || size > 128L * 1024 * 1024) return null;
            return new PatchDownload { Name = name, Size = size, source = new Uri(canonical),
                expected = match.digest.Substring(7).ToLowerInvariant() };
        }

        static bool AllowedRedirect(Uri location)
        {
            return location != null && location.IsAbsoluteUri && location.Scheme == Uri.UriSchemeHttps &&
                location.Port == 443 && location.UserInfo.Length == 0 && location.Fragment.Length == 0 &&
                (location.Host == "release-assets.githubusercontent.com" ||
                 location.Host == "objects.githubusercontent.com");
        }

        async Task Fetch(HttpClient client, FileStream output, IProgress<int> progress, CancellationToken cancel)
        {
            var url = source;
            for (int hop = 0; hop <= 3; hop++)
            {
                using (var response = await client.GetAsync(url, HttpCompletionOption.ResponseHeadersRead, cancel)
                                                  .ConfigureAwait(false))
                {
                    int status = (int)response.StatusCode;
                    if (status == 301 || status == 302 || status == 303 || status == 307 || status == 308)
                    {
                        url = response.Headers.Location;
                        if (!AllowedRedirect(url)) throw new InvalidDataException("补丁下载地址不可信。");
                        continue;
                    }
                    if (response.StatusCode != HttpStatusCode.OK || response.Content == null)
                        throw new IOException("补丁下载失败，请稍后再试或打开发布页。");
                    var length = response.Content.Headers.ContentLength;
                    if (length.HasValue && length.Value != Size)
                        throw new InvalidDataException("补丁大小不符。");
                    // On .NET Framework abort a stalled response even if the stream ignores its read token.
                    using (cancel.Register(response.Dispose))
                    using (var input = await response.Content.ReadAsStreamAsync().ConfigureAwait(false))
                    {
                        var buffer = new byte[65536];
                        long received = 0;
                        int previous = 0;
                        while (true)
                        {
                            int count = await input.ReadAsync(buffer, 0, buffer.Length, cancel).ConfigureAwait(false);
                            if (count == 0) break;
                            received += count;
                            if (received > Size) throw new InvalidDataException("补丁超过预期大小。");
                            await output.WriteAsync(buffer, 0, count, cancel).ConfigureAwait(false);
                            int percent = (int)(received * 99 / Size);
                            if (progress != null && percent > previous) progress.Report(previous = percent);
                        }
                        if (received != Size) throw new InvalidDataException("补丁下载不完整。");
                        return;
                    }
                }
            }
            throw new InvalidDataException("补丁重定向次数过多。");
        }

        static void CheckPath(string path)
        {
            for (string p = path; !String.IsNullOrEmpty(p); p = Path.GetDirectoryName(p))
            {
                try
                {
                    if ((File.GetAttributes(p) & FileAttributes.ReparsePoint) != 0)
                        throw new IOException("更新缓存不能使用目录或文件链接。");
                }
                catch (FileNotFoundException) { }
                catch (DirectoryNotFoundException) { }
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

        async Task<bool> Matches(string path, CancellationToken cancel)
        {
            CheckPath(path);
            if (!File.Exists(path)) return false;
            using (var file = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.Read, 65536, true))
            using (var hash = new SHA256Cng())
            {
                FileInfoData info;
                if (!GetFileInformationByHandle(file.SafeFileHandle, out info) || info.Links != 1)
                    throw new IOException("补丁缓存包含无效文件或硬链接。");
                if (file.Length != Size) return false;
                var buffer = new byte[65536];
                int count;
                while ((count = await file.ReadAsync(buffer, 0, buffer.Length, cancel).ConfigureAwait(false)) > 0)
                    hash.TransformBlock(buffer, 0, count, buffer, 0);
                hash.TransformFinalBlock(buffer, 0, 0);
                return BitConverter.ToString(hash.Hash).Replace("-", "").ToLowerInvariant() == expected;
            }
        }

        static async Task<FileStream> Acquire(string path, CancellationToken cancel)
        {
            while (true)
            {
                cancel.ThrowIfCancellationRequested();
                CheckPath(path);
                try
                {
                    return new FileStream(path, FileMode.CreateNew, FileAccess.Write, FileShare.None,
                                          1, FileOptions.DeleteOnClose);
                }
                catch (IOException error)
                {
                    int code = error.HResult & 0xffff;
                    if (code != 32 && code != 80 && code != 183) throw;
                }
                await Task.Delay(150, cancel).ConfigureAwait(false);
            }
        }

        public async Task<string> DownloadAsync(string home, IProgress<int> progress, CancellationToken cancel,
                                                HttpMessageHandler handler = null, Action beforeWrite = null)
        {
            cancel.ThrowIfCancellationRequested();
            string folder = Path.GetFullPath(Path.Combine(home, "Updates"));
            string path = Path.Combine(folder, Name);
            CheckPath(path);
            Directory.CreateDirectory(folder);
            if (progress != null) progress.Report(0);
            using (var timeout = CancellationTokenSource.CreateLinkedTokenSource(cancel))
            {
                timeout.CancelAfter(TimeSpan.FromMinutes(10));
                var token = timeout.Token;
                using (await Acquire(path + ".lock", token).ConfigureAwait(false))
                {
                    if (!await Matches(path, token).ConfigureAwait(false))
                    {
                        if (beforeWrite != null) beforeWrite();
                        token.ThrowIfCancellationRequested();
                        string temp = Path.Combine(folder, Guid.NewGuid().ToString("N") + ".part");
                        CheckPath(temp);
                        var output = new FileStream(temp, FileMode.CreateNew, FileAccess.Write, FileShare.None, 65536, true);
                        try
                        {
                            using (output)
                            using (var client = new HttpClient(handler ?? new HttpClientHandler {
                                    AllowAutoRedirect = false, UseCookies = false }))
                            {
                                client.DefaultRequestHeaders.UserAgent.ParseAdd("S3Studio");
                                await Fetch(client, output, progress, token).ConfigureAwait(false);
                                output.Flush(true);
                            }
                            if (!await Matches(temp, token).ConfigureAwait(false))
                                throw new InvalidDataException("补丁 SHA-256 校验失败，请稍后重试。");
                            token.ThrowIfCancellationRequested();
                            CheckPath(path);
                            if (File.Exists(path)) File.Replace(temp, path, null);
                            else File.Move(temp, path);
                        }
                        catch
                        {
                            token.ThrowIfCancellationRequested();
                            throw;
                        }
                        finally
                        {
                            CheckPath(temp);
                            File.Delete(temp);
                        }
                    }
                    token.ThrowIfCancellationRequested();
                    if (progress != null) progress.Report(100);
                    return path;
                }
            }
        }
    }
}
