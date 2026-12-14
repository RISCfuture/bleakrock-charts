using System;
using System.Diagnostics;
using System.Net;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;

namespace Bleakrock
{
    // One paired browser tab. A new tab must receive fresh in-game approval.
    internal sealed class Bridge : IDisposable
    {
        public const string Prefix = "http://127.0.0.1:26773/";
        private readonly HttpListener server = new HttpListener();
        private readonly Stopwatch clock = Stopwatch.StartNew();
        private readonly object gate = new object();
        private string pending, pendingOrigin, current, latest;
        private long deadline, lastPoll, sampled;
        private const string Idle = "{\"v\":1,\"state\":\"waiting\"}";

        public Bridge()
        {
            server.Prefixes.Add(Prefix);
            server.Start();
            new Thread(Serve) { IsBackground = true, Name = "Bleakrock Connect" }.Start();
        }

        public void Dispose() { server.Close(); }

        public string PendingOrigin
        {
            get { lock (gate) return clock.ElapsedMilliseconds < deadline ? pendingOrigin : null; }
        }

        public bool Active
        {
            get { lock (gate) return current != null && clock.ElapsedMilliseconds - lastPoll < 5000; }
        }

        public void Approve(string origin)
        {
            lock (gate)
            {
                if (origin != PendingOrigin || pending == null) return;
                current = pending;
                latest = pending = pendingOrigin = null;
                lastPoll = clock.ElapsedMilliseconds;
            }
        }

        public void Publish(string json)
        {
            lock (gate)
            {
                latest = json;
                sampled = clock.ElapsedMilliseconds;
            }
        }

        private void Serve()
        {
            while (server.IsListening)
            {
                HttpListenerContext ctx;
                try { ctx = server.GetContext(); }
                catch (HttpListenerException) { break; }
                catch (ObjectDisposedException) { break; }
                try
                {
                    using (HttpListenerResponse res = ctx.Response)
                    {
                        string body = Handle(ctx.Request, res);
                        byte[] bytes = Encoding.UTF8.GetBytes(body);
                        res.ContentType = "application/json";
                        res.ContentLength64 = bytes.Length;
                        res.OutputStream.Write(bytes, 0, bytes.Length);
                    }
                }
                catch (Exception) { /* Browser disconnected or sent a malformed request. */ }
            }
        }

        private string Handle(HttpListenerRequest req, HttpListenerResponse res)
        {
            string origin = req.Headers["Origin"];
            string path = req.RawUrl;
            res.Headers["Cache-Control"] = "no-store";
            if (req.Headers["Host"] != "127.0.0.1:26773" ||
                (origin != "https://riscfuture.github.io" && origin != "http://127.0.0.1:8962") ||
                (path != "/v1/aircraft" && path != "/v1/pair" && path != "/v1/disconnect"))
                return Status(res, 403);

            res.Headers["Access-Control-Allow-Origin"] = origin;
            res.Headers["Vary"] = "Origin";
            if (req.HttpMethod == "OPTIONS")
            {
                res.Headers["Access-Control-Allow-Methods"] = "GET, POST";
                res.Headers["Access-Control-Allow-Headers"] = "Authorization";
                res.Headers["Access-Control-Max-Age"] = "600";
                return Status(res, 200);
            }
            string token = req.Headers["Authorization"];
            if (req.HttpMethod != (path == "/v1/aircraft" ? "GET" : "POST") ||
                token == null || !Regex.IsMatch(token, @"\ABearer [0-9a-f]{64}\z"))
                return Status(res, 403);

            string key = origin + "/" + token;
            lock (gate)
            {
                long now = clock.ElapsedMilliseconds;
                if (path == "/v1/disconnect")
                {
                    if (pending == key) pending = pendingOrigin = null;
                    if (current == key) latest = current = null;
                    return Status(res, 200);
                }
                if (current == key)
                {
                    lastPoll = now;
                    if (latest == null) return Idle;
                    if (now - sampled > 2500) return "{\"v\":1,\"state\":\"stale\"}";
                    return latest;
                }
                if (path == "/v1/pair")
                {
                    if (PendingOrigin != null && pending != key) return Status(res, 409);
                    pending = key;
                    pendingOrigin = origin;
                    deadline = now + 45000;
                }
                return Status(res, pending == key && now < deadline ? 202 : 401);
            }
        }

        private static string Status(HttpListenerResponse response, int code)
        {
            response.StatusCode = code;
            return "{\"v\":1,\"status\":" + code + "}";
        }
    }
}
