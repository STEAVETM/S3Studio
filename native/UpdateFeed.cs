using System;
using System.IO;
using System.Net;
using System.Net.Http;
using System.Runtime.Serialization;
using System.Runtime.Serialization.Json;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
using System.Xml;

namespace S3Studio
{
    internal sealed class UpdateFeed
    {
        const string Api = "https://api.github.com/repos/STEAVETM/S3Studio/releases?per_page=100&page=";
        const string Releases = "https://github.com/STEAVETM/S3Studio/releases/tag/";
        static readonly Regex Stable = new Regex(@"\A[vV]?([0-9]+\.[0-9]+\.[0-9]+)\z");
        static readonly Regex Required = new Regex(@"<!--\s*s3studio-update:\s*required\s*-->",
            RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);

        [DataContract]
        sealed class Release
        {
            [DataMember(IsRequired = true)] public string tag_name { get; set; }
            [DataMember(IsRequired = true)] public bool draft { get; set; }
            [DataMember(IsRequired = true)] public bool prerelease { get; set; }
            [DataMember] public string body { get; set; }
            [DataMember] public PatchDownload.Asset[] assets { get; set; }
        }

        public Version Latest { get; private set; }
        public Version RequiredSince { get; private set; }
        public string ReleasePage { get; private set; }
        public PatchDownload Patch { get; private set; }

        // An exclusive file handles simultaneous launches of the project centre,
        // editor and standalone library. Only a successful read advances the clock.
        internal static async Task<UpdateFeed> CheckStartupAsync(bool enabled, string home, Version current,
            CancellationToken cancel, HttpMessageHandler handler = null, Action beforeWrite = null)
        {
            if (!enabled) return null;
            try
            {
                if (beforeWrite != null) beforeWrite();
                using (var stamp = File.Open(Path.Combine(home, "UpdateCheck.utc"), FileMode.OpenOrCreate,
                                              FileAccess.ReadWrite, FileShare.None))
                {
                    var bytes = new byte[8];
                    if (stamp.Read(bytes, 0, bytes.Length) == bytes.Length)
                    {
                        long last = BitConverter.ToInt64(bytes, 0), now = DateTime.UtcNow.Ticks;
                        if (last > 0 && last <= now && now - last < TimeSpan.TicksPerDay) return null;
                    }
                    var feed = await ReadAsync(current, cancel, handler).ConfigureAwait(false);
                    cancel.ThrowIfCancellationRequested();
                    if (beforeWrite != null) beforeWrite();
                    stamp.Position = 0;
                    stamp.Write(BitConverter.GetBytes(DateTime.UtcNow.Ticks), 0, 8);
                    stamp.SetLength(8);
                    return feed.Latest > current ? feed : null;
                }
            }
            catch (IOException) { return null; }
            catch (UnauthorizedAccessException) { return null; }
        }

        void Include(Release item, Version current)
        {
            if (item == null || String.IsNullOrEmpty(item.tag_name)) throw new SerializationException();
            if (item.draft || item.prerelease) return;
            var tag = Stable.Match(item.tag_name);
            Version version;
            if (!tag.Success || !Version.TryParse(tag.Groups[1].Value, out version)) return;
            if (Latest == null || version > Latest)
            {
                Latest = version;
                // Only the validated numeric tag is used. Never follow URLs from the response.
                ReleasePage = Releases + item.tag_name;
                // Only a direct patch to the newest stable release can be offered.
                Patch = PatchDownload.Select(current, version, item.tag_name, item.assets);
            }
            else if (version == Latest) Patch = null; // Ambiguous tags for the same version.
            if (version > current && (RequiredSince == null || version > RequiredSince)
                && Required.IsMatch(item.body ?? ""))
                RequiredSince = version;
        }

        public static async Task<UpdateFeed> ReadAsync(Version current, CancellationToken cancel,
                                                      HttpMessageHandler handler = null)
        {
            // Older .NET Framework defaults may offer only SSL3/TLS 1.0.
            // Preserve OS protocol negotiation (zero) on newer runtimes.
            if (handler == null && (int)ServicePointManager.SecurityProtocol != 0
                && (ServicePointManager.SecurityProtocol & SecurityProtocolType.Tls12) == 0)
                ServicePointManager.SecurityProtocol = SecurityProtocolType.Tls12;
            var result = new UpdateFeed();
            var reader = new DataContractJsonSerializer(typeof(Release[]));
            var limits = new XmlDictionaryReaderQuotas { MaxDepth = 64, MaxStringContentLength = 512 * 1024 };
            using (var client = new HttpClient(handler ?? new HttpClientHandler {
                AllowAutoRedirect = false, UseCookies = false }))
            {
                client.DefaultRequestHeaders.UserAgent.ParseAdd("S3Studio");
                client.DefaultRequestHeaders.Accept.ParseAdd("application/vnd.github+json");
                client.MaxResponseContentBufferSize = 8 * 1024 * 1024;
                // A newer feature release must never mask an intervening required fix.
                // Insist on a complete result before making an "optional" recommendation.
                for (int page = 1; page <= 20; ++page)
                {
                    using (var response = await client.GetAsync(Api + page, cancel).ConfigureAwait(false))
                    {
                        if (response.StatusCode == HttpStatusCode.Forbidden || (int)response.StatusCode == 429)
                            throw new InvalidDataException("GitHub 暂时限制了访问，请稍后重试。");
                        if (response.StatusCode != HttpStatusCode.OK)
                            throw new InvalidDataException("GitHub 暂时无法提供版本信息，请稍后重试。");
                        using (var stream = await response.Content.ReadAsStreamAsync().ConfigureAwait(false))
                        using (var json = JsonReaderWriterFactory.CreateJsonReader(stream, limits))
                        {
                            // The serializer alone would silently treat an error object as an empty page.
                            json.MoveToContent();
                            if (json.GetAttribute("type") != "array") throw new SerializationException();
                            var releases = (Release[])reader.ReadObject(json);
                            if (releases == null || releases.Length > 100) throw new SerializationException();
                            foreach (var release in releases) result.Include(release, current);
                            cancel.ThrowIfCancellationRequested();
                            if (releases.Length < 100)
                            {
                                if (result.Latest == null)
                                    throw new InvalidDataException("尚未找到可用的正式版，请稍后重试。");
                                return result;
                            }
                        }
                    }
                }
                throw new InvalidDataException("无法获取完整的版本记录，请稍后重试。");
            }
        }
    }
}
