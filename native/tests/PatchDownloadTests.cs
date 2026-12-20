// Offline only. Compile with UpdateFeed.cs and PatchDownload.cs, referencing
// System.Net.Http.dll and System.Runtime.Serialization.dll.
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Net;
using System.Net.Http;
using System.Security.Cryptography;
using System.Threading;
using System.Threading.Tasks;

namespace S3Studio
{
    static class PatchDownloadTests
    {
        const string Name = "S3Studio-2.0.33-Patch-from-2.0.32-Windows-x64.exe";
        const string Source = "https://github.com/STEAVETM/S3Studio/releases/download/v2.0.33/" + Name;
        const string Redirect = "https://release-assets.githubusercontent.com/github-production-release-asset/42/example";
        static readonly byte[] Data = Enumerable.Range(0, 140000).Select(i => (byte)i).ToArray();
        static string Hash()
        {
            using (var sha = SHA256.Create())
                return BitConverter.ToString(sha.ComputeHash(Data)).Replace("-", "").ToLowerInvariant();
        }

        static readonly string Asset = "{\"name\":\"" + Name + "\",\"browser_download_url\":\"" + Source +
            "\",\"size\":140000,\"digest\":\"sha256:" + Hash() + "\",\"state\":\"uploaded\"}";

        static string Release(string asset)
        {
            return "{\"tag_name\":\"v2.0.33\",\"prerelease\":false,\"draft\":false,\"assets\":[" + asset + "]}";
        }

        sealed class Mock : HttpMessageHandler
        {
            public int Requests;
            public string Destination;
            public byte[] Body = Data;
            public string Page;
            public int Delay;
            protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
            {
                Requests++;
                if (Page != null)
                {
                    Assert(request.RequestUri.Host == "api.github.com");
                    return new HttpResponseMessage(HttpStatusCode.OK) { Content = new StringContent(Page) };
                }
                Assert(request.Method == HttpMethod.Get && request.Headers.Authorization == null);
                if (Requests == 1 && Destination != null)
                {
                    Assert(request.RequestUri.AbsoluteUri == Source);
                    var response = new HttpResponseMessage(HttpStatusCode.Redirect);
                    response.Headers.Location = new Uri(Destination);
                    return response;
                }
                Assert(request.RequestUri.AbsoluteUri == (Destination == null ? Source : Redirect));
                if (Delay > 0) await Task.Delay(Delay, token);
                return new HttpResponseMessage(HttpStatusCode.OK) { Content = new ByteArrayContent(Body) };
            }
        }

        sealed class Reports : IProgress<int>
        {
            public List<int> Values = new List<int>();
            public Action<int> Hook;
            public void Report(int n)
            {
                Assert(n >= 0 && n <= 100 && (Values.Count == 0 || n >= Values.Last()));
                Values.Add(n);
                if (Hook != null) Hook(n);
            }
        }

        static UpdateFeed Read(string releases)
        {
            return UpdateFeed.ReadAsync(new Version(2, 0, 32), CancellationToken.None,
                new Mock { Page = "[" + releases + "]" }).GetAwaiter().GetResult();
        }

        static void Assert(bool ok)
        {
            if (!ok) throw new Exception("Patch test failed");
        }

        static void Fails<T>(Func<Task<string>> run) where T : Exception
        {
            try { run().GetAwaiter().GetResult(); }
            catch (T) { return; }
            throw new Exception("Expected " + typeof(T));
        }

        static void Main()
        {
            var release = Release(Asset);
            var patch = Read(release).Patch;
            Assert(patch != null && patch.Name == Name && patch.Size == Data.Length);
            var preview = release.Replace("\"prerelease\":false", "\"prerelease\":true");
            var stable = Release("").Replace("2.0.33", "2.0.32");
            Assert(Read(stable + "," + preview).Patch == null);
            var optedIn = UpdateFeed.ReadAsync(new Version(2,0,32), CancellationToken.None,
                new Mock { Page = "[" + preview + "," + stable + "]" }, true).GetAwaiter().GetResult();
            Assert(optedIn.IsPrerelease && optedIn.Patch.Name == Name);
            Console.WriteLine("PASS only opted-in clients can select a pre-release patch");
            var multi = Asset.Replace("from-2.0.32", "from-2.0.30-or-2.0.32");
            Assert(Read(Release(multi)).Patch.Name == Name.Replace("from-2.0.32", "from-2.0.30-or-2.0.32"));
            Assert(Read(Release(multi + "," + Asset)).Patch == null);
            foreach (string list in new[] { "2.0.30-or-2.0.31", "2.0.32-or-2.0.32", "2.0.32-or-2.0.33",
                "2.0.32-or-2.0.30", "2.0.30-or-2.0.032", "2.0.30-or-2.0.32.0", "2.0.32-or-../" })
                Assert(Read(Release(Asset.Replace("from-2.0.32", "from-" + list))).Patch == null);
            Console.WriteLine("PASS enumerated baselines, reject gaps, invalid versions and overlap");
            foreach (string bad in new[] { "", Asset.Replace("from-2.0.32", "from-2.0.31"),
                Asset.Replace("sha256:", "sha1:"), Asset.Replace(Hash(), "0123"), Asset.Replace("140000", "0"),
                Asset.Replace("140000", "999999999"), Asset.Replace("STEAVETM", "other"),
                Asset.Replace("uploaded", "starter"), Asset + "," + Asset })
            {
                var fallback = Read(Release(bad));
                Assert(fallback.Patch == null && fallback.ReleasePage == "https://github.com/STEAVETM/S3Studio/releases/tag/v2.0.33");
            }
            var newer = Release("").Replace("2.0.33", "2.0.34");
            Assert(Read(release + "," + newer).Patch == null && Read(newer + "," + release).Patch == null);
            Assert(Read(release + "," + release).Patch == null);
            Assert(Read(release + "," + newer.Replace("\"draft\":false", "\"draft\":true")).Patch != null);
            Console.WriteLine("PASS direct match, exact repository, digest, size, ambiguity, latest and fallback");

            string home = Path.Combine(Path.GetTempPath(), "patch-tests-" + Guid.NewGuid().ToString("N"));
            string updates = Path.Combine(home, "Updates"), path = Path.Combine(updates, Name);
            var none = CancellationToken.None;
            try
            {
                foreach (string bad in new[] { "http://release-assets.githubusercontent.com/download",
                    "https://github.com.evil.example/download", "https://user@objects.githubusercontent.com/",
                    "https://release-assets.githubusercontent.com:444/download", "https://example.invalid/file" })
                {
                    var unsafeSource = new Mock { Destination = bad };
                    Fails<InvalidDataException>(() => patch.DownloadAsync(home, null, none, unsafeSource));
                    Assert(unsafeSource.Requests == 1);
                }
                Fails<InvalidDataException>(() => patch.DownloadAsync(home, null, none, new Mock { Body = new byte[Data.Length] }));
                Fails<InvalidDataException>(() => patch.DownloadAsync(home, null, none, new Mock { Body = new byte[5] }));
                var full = new Mock();
                Fails<IOException>(() => patch.DownloadAsync(home, null, none, full, () => { throw new IOException(); }));
                Assert(full.Requests == 0 && !Directory.EnumerateFileSystemEntries(updates).Any());

                using (var cancel = new CancellationTokenSource())
                {
                    var reports = new Reports { Hook = n => { if (n > 0) cancel.Cancel(); } };
                    Fails<OperationCanceledException>(() => patch.DownloadAsync(home, reports, cancel.Token, new Mock()));
                    Assert(reports.Values.Last() != 100 && !Directory.EnumerateFileSystemEntries(updates).Any());
                }
                Console.WriteLine("PASS redirect allowlist, size, integrity, disk refusal and cancellation cleanup");

                var first = new Mock { Delay = 400, Destination = Redirect };
                var second = new Mock();
                var progress = new Reports { Hook = n => Assert(n == 100 || !File.Exists(path)) };
                var one = patch.DownloadAsync(home, progress, none, first);
                var two = patch.DownloadAsync(home, null, none, second);
                using (var stop = new CancellationTokenSource(50))
                    Fails<OperationCanceledException>(() => patch.DownloadAsync(home, null, stop.Token, new Mock()));
                Task.WaitAll(one, two);
                Assert(one.Result == path && two.Result == path && first.Requests == 2 && second.Requests == 0);
                Assert(progress.Values.First() == 0 && progress.Values.Last() == 100 && File.ReadAllBytes(path).SequenceEqual(Data));
                File.WriteAllBytes(path, new byte[Data.Length]);
                var retry = new Mock();
                Assert(patch.DownloadAsync(home, null, none, retry).GetAwaiter().GetResult() == path && retry.Requests == 1);
                Assert(File.ReadAllBytes(path).SequenceEqual(Data));
                Assert(Directory.GetFiles(updates).Length == 1);
                Console.WriteLine("PASS atomic publication, parallel reuse, progress, cancelled waiter, stale cache repair");
            }
            finally
            {
                File.Delete(path);
                if (Directory.Exists(updates)) Directory.Delete(updates);
                if (Directory.Exists(home)) Directory.Delete(home);
            }
        }
    }
}
