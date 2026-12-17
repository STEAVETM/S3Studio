// Offline executable. Compile together with UpdateFeed.cs and reference
// System.Net.Http.dll and System.Runtime.Serialization.dll.
using System;
using System.IO;
using System.Linq;
using System.Net;
using System.Net.Http;
using System.Runtime.Serialization;
using System.Threading;
using System.Threading.Tasks;

namespace S3Studio
{
    static class UpdateFeedTests
    {
        const string Required = "修复故障\\n<!-- s3studio-update:required -->\\n其他改进";
        const string Optional = "<!-- s3studio-update:optional -->";
        static readonly Version Current = new Version(2, 0, 9);

        static string Release(string tag, string body = "", bool draft = false, bool prerelease = false)
        {
            return "{\"tag_name\":\"" + tag + "\",\"draft\":" + (draft ? "true" : "false") +
                ",\"prerelease\":" + (prerelease ? "true" : "false") + ",\"body\":" +
                (body == null ? "null" : "\"" + body + "\"") +
                ",\"html_url\":\"https://example.org/fake\",\"assets\":[{\"name\":\"Setup.exe\"}]}";
        }

        sealed class Fixture : HttpMessageHandler
        {
            readonly string[] pages;
            public int Requests;
            public Fixture(params string[] data) { pages = data; }

            protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request,
                                                                        CancellationToken cancel)
            {
                int page = ++Requests;
                Assert(request.Method == HttpMethod.Get && request.RequestUri.AbsoluteUri ==
                    "https://api.github.com/repos/STEAVETM/S3Studio/releases?per_page=100&page=" + page);
                Assert(request.Headers.UserAgent.Count == 1 && request.Headers.Authorization == null);
                if (pages[page-1] == "timeout") await Task.Delay(5000, cancel);
                if (pages[page-1] == "offline") throw new HttpRequestException();
                if (pages[page-1] == "limited") return new HttpResponseMessage((HttpStatusCode)429);
                return new HttpResponseMessage(HttpStatusCode.OK) { Content = new StringContent(pages[page-1]) };
            }
        }

        static void Assert(bool ok)
        {
            if (!ok) throw new Exception("Update check assertion failed");
        }

        static UpdateFeed Read(params string[] pages)
        {
            var fixture = new Fixture(pages);
            var result = UpdateFeed.ReadAsync(Current, CancellationToken.None, fixture).GetAwaiter().GetResult();
            Assert(fixture.Requests == pages.Length);
            return result;
        }

        static void Fails<T>(Action action) where T : Exception
        {
            try { action(); }
            catch (T) { return; }
            throw new Exception("Expected " + typeof(T));
        }

        static void StartupChecks()
        {
            var home = Directory.CreateDirectory(Path.Combine(Path.GetTempPath(), Guid.NewGuid().ToString("N")));
            var stamp = Path.Combine(home.FullName, "UpdateCheck.utc");
            var newer = "[" + Release("v2.0.23", Required) + "]";
            Func<bool, Fixture, UpdateFeed> run = (enabled, source) =>
                UpdateFeed.CheckStartupAsync(enabled, home.FullName, Current, CancellationToken.None, source)
                          .GetAwaiter().GetResult();
            try
            {
                var skipped = new Fixture(newer);
                Assert(run(false, skipped) == null && skipped.Requests == 0 && !File.Exists(stamp));
                Assert(UpdateFeed.CheckStartupAsync(true, home.FullName, Current, CancellationToken.None, skipped,
                    () => { throw new IOException("Low disk space"); }).GetAwaiter().GetResult() == null);
                Assert(skipped.Requests == 0 && !File.Exists(stamp));
                Fails<HttpRequestException>(() => run(true, new Fixture("offline")));
                var found = run(true, new Fixture(newer));
                Assert(found != null && found.RequiredSince == new Version(2, 0, 23));
                Assert(run(true, skipped) == null && skipped.Requests == 0);
                File.WriteAllBytes(stamp, BitConverter.GetBytes(DateTime.UtcNow.AddHours(-25).Ticks));
                using (File.Open(stamp, FileMode.Open, FileAccess.ReadWrite, FileShare.None))
                    Assert(run(true, skipped) == null && skipped.Requests == 0);
                var current = new Fixture("[" + Release("v2.0.9") + "]");
                Assert(run(true, current) == null && current.Requests == 1);
                Assert(run(true, skipped) == null && skipped.Requests == 0);
                Assert(Read(newer).RequiredSince != null);
                Console.WriteLine("PASS: opted out, retry on failure, 24-hour interval, parallel windows, manual bypass.");
            }
            finally { File.Delete(stamp); home.Delete(); }
        }

        static void Main()
        {
            StartupChecks();
            var mixed = Read("[" + String.Join(",", Release("v2.0.9", Required), Release("v2.0.11", Optional),
                Release("v2.0.10", Required), Release("v2.0.12-rc1", Required), Release("v9.0.0", Required, true),
                Release("v3.0.0", Required, false, true), Release("v3.1.0/../fake", Required)) + "]");
            Assert(mixed.Latest == new Version(2, 0, 11) && mixed.RequiredSince == new Version(2, 0, 10));
            Assert(mixed.ReleasePage == "https://github.com/STEAVETM/S3Studio/releases/tag/v2.0.11");
            var fresh = Read("[" + Release("v2.0.9", Required) + "," + Release("2.0.8", Required) + "]");
            Assert(fresh.Latest == Current && fresh.RequiredSince == null);
            var feature = Read("[" + Release("2.0.10", null) + "," + Release("v2.0.9", Required) + "]");
            Assert(feature.Latest == new Version(2, 0, 10) && feature.RequiredSince == null);
            Assert(Read("[" + Release("v3.0.0", Optional) + "]").RequiredSince == null);
            var fix = Read("[" + Release("v2.1.0", Required) + "]");
            Assert(fix.Latest == fix.RequiredSince && fix.Latest == new Version(2, 1, 0));
            var full = "[" + String.Join(",", Enumerable.Range(11, 100).Select(i => Release("v2.0." + i))) + "]";
            var newer = "[" + String.Join(",", Enumerable.Range(111, 100).Select(i => Release("v2.0." + i))) + "]";
            var paged = Read(newer, full, "[" + Release("v2.0.10", Required) + "]");
            Assert(paged.Latest == new Version(2, 0, 210) && paged.RequiredSince == new Version(2, 0, 10));
            Fails<InvalidDataException>(() => Read(full, "limited"));
            Fails<HttpRequestException>(() => Read(full, "offline"));
            Fails<SerializationException>(() => Read(full, "[{\"tag_name\":\"v2.0.10\"}]"));
            Fails<SerializationException>(() => Read(full, "{\"message\":\"unavailable\"}"));
            Fails<SerializationException>(() => Read("not JSON"));
            Fails<InvalidDataException>(() => Read("[]"));
            using (var timeout = new CancellationTokenSource(100))
                Fails<OperationCanceledException>(() => UpdateFeed.ReadAsync(Current, timeout.Token,
                    new Fixture("timeout")).GetAwaiter().GetResult());
            Console.WriteLine("PASS: release filtering, ordering, skipped fixes, safe links, paging, errors, cancellation.");
        }
    }
}
