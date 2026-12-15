using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Net;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;

namespace Bleakrock
{
    // One approval at a time. Each device has a separate, revocable session.
    internal sealed class Bridge : IDisposable
    {
        public const string Prefix = "http://127.0.0.1:26773/";
        private readonly HttpListener server = new HttpListener();
        private readonly Stopwatch clock = Stopwatch.StartNew();
        private readonly object gate = new object();
        private readonly Dictionary<string, Device> devices = new Dictionary<string, Device>();
        private Device pending;
        private string latest, environment;
        private long deadline, lastPoll, sampled;
        private const string Idle = "{\"v\":1,\"state\":\"waiting\"}";

        internal sealed class Device
        {
            public string Key, Label;
            public bool Lan;
            public long Seen;
        }

        public Bridge()
        {
            server.Prefixes.Add(Prefix);
            server.Start();
            Listen(server, null);
        }

        public void Dispose() { server.Close(); }

        public Device Pending
        {
            get { lock (gate) return clock.ElapsedMilliseconds < deadline ? pending : null; }
        }

        public Device[] Devices
        {
            get { lock (gate) return new List<Device>(devices.Values).ToArray(); }
        }

        public bool Active
        {
            get { lock (gate) return devices.Count > 0 && clock.ElapsedMilliseconds - lastPoll < 5000; }
        }

        public void Approve(Device device)
        {
            lock (gate)
            {
                if (device == null || device != Pending) return;
                if (!Active) latest = environment = null;
                devices[device.Key] = device;
                device.Seen = lastPoll = clock.ElapsedMilliseconds;
                pending = null;
            }
        }

        public void Revoke(Device device)
        {
            lock (gate)
            {
                if (device == pending) pending = null;
                if (device != null) devices.Remove(device.Key);
            }
        }

        public void StopLan()
        {
            lock (gate)
            {
                if (pending != null && pending.Lan) pending = null;
                foreach (Device d in Devices) if (d.Lan) devices.Remove(d.Key);
            }
        }

        public void PublishEnvironment(string snapshot)
        {
            lock (gate) environment = snapshot;
        }

        public void Publish(string json)
        {
            lock (gate)
            {
                latest = json;
                if (json == null) environment = null;
                sampled = clock.ElapsedMilliseconds;
            }
        }

        public void Listen(HttpListener listener, TabletHost lan)
        {
            new Thread(delegate()
            {
                while (listener.IsListening)
                {
                    try
                    {
                        HttpListenerContext ctx = listener.GetContext();
                        ThreadPool.QueueUserWorkItem(delegate { Serve(ctx, lan); });
                    }
                    catch (HttpListenerException) { break; }
                    catch (ObjectDisposedException) { break; }
                }
            }) { IsBackground = true, Name = "Bleakrock Connect" }.Start();
        }

        private void Serve(HttpListenerContext ctx, TabletHost lan)
        {
            try
            {
                using (HttpListenerResponse res = ctx.Response)
                {
                    var req = ctx.Request;
                    res.Headers["Cache-Control"] = "no-store";
                    if (lan != null)
                    {
                        // Unity's Mono listener sometimes resets a reused WebKit connection.
                        res.KeepAlive = false;
                        if (!lan.Accept(req)) { res.StatusCode = 403; return; }
                        if (!req.RawUrl.StartsWith("/v1/", StringComparison.Ordinal))
                        {
                            lan.Serve(req, res);
                            return;
                        }
                    }
                    string body = Handle(req, res, lan);
                    byte[] bytes = Encoding.UTF8.GetBytes(body);
                    res.ContentType = "application/json";
                    res.ContentLength64 = bytes.Length;
                    res.OutputStream.Write(bytes, 0, bytes.Length);
                }
            }
            catch (Exception) { /* A browser can close a socket mid-response. */ }
        }

        private string Handle(HttpListenerRequest req, HttpListenerResponse res, TabletHost lan)
        {
            string origin = req.Headers["Origin"];
            string path = req.RawUrl;
            bool read = path == "/v1/aircraft" || path == "/v1/environment";
            if (!read && path != "/v1/pair" && path != "/v1/disconnect") return Status(res, 403);
            if (lan == null)
            {
                if (req.Headers["Host"] != "127.0.0.1:26773" ||
                    (origin != "https://riscfuture.github.io" && origin != "http://127.0.0.1:8962"))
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
            }
            else
            {
                // Browsers typically omit Origin on same-origin GETs.
                if (origin != lan.Origin && !(read && origin == null)) return Status(res, 403);
                origin = req.RemoteEndPoint.Address.ToString();
            }
            string token = req.Headers["Authorization"];
            if (req.HttpMethod != (read ? "GET" : "POST") ||
                token == null || !Regex.IsMatch(token, @"\ABearer [0-9a-f]{64}\z"))
                return Status(res, 403);

            string key = origin + "/" + token;
            lock (gate)
            {
                if (lan != null && lan.Stopped) return Status(res, 403);
                long now = clock.ElapsedMilliseconds;
                if (path == "/v1/disconnect")
                {
                    if (pending != null && pending.Key == key) pending = null;
                    devices.Remove(key);
                    return Status(res, 200);
                }
                Device device;
                if (devices.TryGetValue(key, out device))
                {
                    device.Seen = lastPoll = now;
                    if (latest == null) return Idle;
                    if (now - sampled > 2500) return "{\"v\":1,\"state\":\"stale\"}";
                    return path == "/v1/environment" ? (environment ?? Idle) : latest;
                }
                if (path == "/v1/pair")
                {
                    if (Pending != null && pending.Key != key) return Status(res, 409);
                    if (Pending == null)
                    {
                        foreach (Device d in Devices) if (now - d.Seen > 3600000) devices.Remove(d.Key);
                        if (devices.Count >= 6) return Status(res, 429);
                        pending = new Device {Key = key, Lan = lan != null,
                            Label = origin + "   /   " + token.Substring(7, 6).ToUpperInvariant()};
                        deadline = now + 45000;
                    }
                }
                return Status(res, Pending != null && pending.Key == key ? 202 : 401);
            }
        }

        private static string Status(HttpListenerResponse response, int code)
        {
            response.StatusCode = code;
            return "{\"v\":1,\"status\":" + code + "}";
        }
    }
}
