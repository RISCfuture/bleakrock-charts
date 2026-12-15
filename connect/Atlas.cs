using System;
using System.IO;
using System.IO.Compression;
using System.Net;
using System.Security.Cryptography;
using System.Text.RegularExpressions;

namespace Bleakrock
{
    // Keep the archive closed to filesystem traversal. Only indexed web assets
    // can be served, and nothing in a downloaded bundle is extracted or run.
    internal sealed class Atlas : IDisposable
    {
        private const int Limit = 160 * 1024 * 1024;
        private readonly ZipArchive zip;
        private readonly object gate = new object();
        public readonly string Digest;
        public readonly string Filename;

        public Atlas(string file, string digest)
        {
            Filename = file;
            Digest = digest;
            if (!Regex.IsMatch(digest, @"\A[a-f0-9]{64}\z"))
                throw new InvalidDataException("Invalid atlas checksum.");
            var stream = new FileStream(file, FileMode.Open, FileAccess.Read, FileShare.Read);
            try
            {
                if (stream.Length > Limit) throw new InvalidDataException("Atlas exceeds size limit.");
                using (var hash = SHA256.Create())
                    if (BitConverter.ToString(hash.ComputeHash(stream)).Replace("-", "").ToLowerInvariant() != digest)
                        throw new InvalidDataException("Atlas checksum mismatch.");
                stream.Position = 0;
                zip = new ZipArchive(stream, ZipArchiveMode.Read);
                foreach (string name in new[] {"index.html","connect.js","map-assets.json","features.json","app.js"})
                    if (zip.GetEntry(name) == null) throw new InvalidDataException("Incomplete atlas.");
                using (var reader = new StreamReader(zip.GetEntry("index.html").Open()))
                    if (!reader.ReadToEnd().Contains("data-connect=\"lan\""))
                        throw new InvalidDataException("Incompatible atlas.");
            }
            catch { stream.Dispose(); throw; }
        }

        public void Dispose() { lock (gate) zip.Dispose(); }

        public static Atlas Cached(string folder)
        {
            Directory.CreateDirectory(folder);
            var files = new DirectoryInfo(folder).GetFiles("atlas-*.zip");
            Array.Sort(files, (a,b) => b.LastWriteTimeUtc.CompareTo(a.LastWriteTimeUtc));
            foreach (var f in files)
            {
                var match = Regex.Match(f.Name, @"\Aatlas-([a-f0-9]{64})\.zip\z");
                if (!match.Success) continue;
                try { return new Atlas(f.FullName, match.Groups[1].Value); }
                catch (IOException) { }
                catch (InvalidDataException) { }
            }
            return null;
        }

        // Always fetch from the project's HTTPS origin. An interrupted update
        // leaves the last working archive intact, even across game restarts.
        public static Atlas Update(string folder, string current, Func<bool> stopped, Action<string> progress)
        {
            string digest;
            using (var text = new MemoryStream())
            {
                Pages.Download("atlas-v1.sha256", text, 128, stopped);
                digest = System.Text.Encoding.ASCII.GetString(text.ToArray()).Trim();
            }
            if (!Regex.IsMatch(digest, @"\A[a-f0-9]{64}\z")) throw new InvalidDataException("Unexpected atlas checksum.");
            if (current == digest || stopped()) return null;
            progress("Downloading the latest atlas...");
            string target = Path.Combine(folder, "atlas-" + digest + ".zip");
            string temp = Path.Combine(folder, Path.GetRandomFileName());
            try
            {
                using (var output = new FileStream(temp, FileMode.CreateNew, FileAccess.Write))
                    Pages.Download("atlas-v1.zip?v=" + digest, output, Limit, stopped);
                using (new Atlas(temp, digest)) { }
                if (stopped()) return null;
                if (File.Exists(target)) File.Replace(temp, target, null);
                else File.Move(temp, target);
                return new Atlas(target, digest);
            }
            finally { if (File.Exists(temp)) File.Delete(temp); }
        }

        private static string Mime(string path)
        {
            switch (Path.GetExtension(path))
            {
                case ".html": return "text/html; charset=utf-8";
                case ".css": return "text/css; charset=utf-8";
                case ".js": return "text/javascript; charset=utf-8";
                case ".json": return "application/json";
                case ".webp": return "image/webp";
                case ".bin": return "application/octet-stream";
                case ".pdf": return "application/pdf";
                default: return path == "vendor/LICENSE" ? "text/plain" : null;
            }
        }

        public void Serve(HttpListenerRequest req, HttpListenerResponse res)
        {
            if (req.HttpMethod != "GET" && req.HttpMethod != "HEAD") { res.StatusCode = 405; return; }
            string raw = req.RawUrl.Split('?')[0];
            if (raw.Length > 300 || !Regex.IsMatch(raw, @"\A/[a-zA-Z0-9_./-]*\z") ||
                raw.Contains("..") || raw.Contains("//")) { res.StatusCode = 404; return; }
            string path = raw.Substring(1);
            if (path.EndsWith("/") || path == "") path += "index.html";
            byte[] data;
            lock (gate)
            {
                ZipArchiveEntry entry = zip.GetEntry(path);
                if (entry == null && zip.GetEntry(path + "/index.html") != null)
                {
                    res.StatusCode = 302;
                    res.RedirectLocation = raw + "/" + req.Url.Query;
                    return;
                }
                if (entry == null || Mime(path) == null)
                {
                    res.StatusCode = 404;
                    if (!String.IsNullOrEmpty(Path.GetExtension(path))) return;
                    path = "404.html";
                    entry = zip.GetEntry(path);
                }
                if (entry == null || entry.Length > 48 * 1024 * 1024) { res.StatusCode = 404; return; }
                res.ContentType = Mime(path);
                bool immutable = req.Url.Query.StartsWith("?v=") && !path.EndsWith(".html");
                res.Headers["Cache-Control"] = immutable ? "private, max-age=86400" : "no-cache";
                res.Headers["X-Content-Type-Options"] = "nosniff";
                res.Headers["Referrer-Policy"] = "same-origin";
                if (path.EndsWith(".html")) res.Headers["X-Frame-Options"] = "DENY";
                res.ContentLength64 = entry.Length;
                if (req.HttpMethod == "HEAD") return;
                data = new byte[entry.Length];
                using (var input = entry.Open())
                {
                    int n = 0;
                    while (n < data.Length)
                    {
                        int count = input.Read(data, n, data.Length - n);
                        if (count == 0) throw new EndOfStreamException();
                        n += count;
                    }
                }
            }
            res.OutputStream.Write(data, 0, data.Length);
        }
    }
}
