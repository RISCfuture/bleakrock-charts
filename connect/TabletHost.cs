using System;
using System.Collections.Generic;
using System.IO;
using System.Net;
using System.Net.NetworkInformation;
using System.Net.Sockets;
using System.Threading;

namespace Bleakrock
{
    internal sealed class Subnet
    {
        public readonly IPAddress Address;
        private readonly byte[] mask;

        public Subnet(IPAddress address, IPAddress netmask)
        {
            Address = address;
            mask = netmask.GetAddressBytes();
        }

        private static bool Private(byte[] ip)
        {
            return ip.Length == 4 && (ip[0] == 10 || ip[0] == 192 && ip[1] == 168 ||
                ip[0] == 172 && ip[1] >= 16 && ip[1] <= 31);
        }

        public bool Contains(IPAddress remote)
        {
            byte[] ip = remote.GetAddressBytes(), local = Address.GetAddressBytes();
            if (!Private(ip) || !Private(local) || mask.Length != 4 || mask[0] != 255) return false;
            for (int i = 0; i < 4; i++)
                if ((ip[i] & mask[i]) != (local[i] & mask[i])) return false;
            return true;
        }

        public static List<Subnet> Available()
        {
            var result = new List<Subnet>();
            foreach (NetworkInterface adapter in NetworkInterface.GetAllNetworkInterfaces())
            {
                if (adapter.OperationalStatus != OperationalStatus.Up) continue;
                foreach (var ip in adapter.GetIPProperties().UnicastAddresses)
                {
                    if (ip.Address.AddressFamily != AddressFamily.InterNetwork || ip.IPv4Mask == null) continue;
                    var network = new Subnet(ip.Address, ip.IPv4Mask);
                    if (network.Contains(ip.Address)) result.Add(network);
                }
            }
            return result;
        }
    }

    // Created only by an explicit in-game action. Never listen on a wildcard.
    internal sealed class TabletHost : IDisposable
    {
        private readonly Bridge bridge;
        private readonly Subnet network;
        private readonly string folder;
        private readonly object gate = new object();
        private HttpListener listener;
        private Atlas atlas;
        public readonly string Origin;
        public volatile bool Stopped, Ready, Failed;
        public volatile string Status = "Opening atlas...";

        public TabletHost(Bridge bridge, Subnet network, string folder)
        {
            this.bridge = bridge;
            this.network = network;
            this.folder = folder;
            Origin = "http://" + network.Address + ":26774";
            new Thread(Start) { IsBackground = true, Name = "Bleakrock tablet atlas" }.Start();
        }

        private void Start()
        {
            try
            {
                Atlas cached = Atlas.Cached(folder);
                if (cached != null) Install(cached);
                if (Stopped) return;
                Status = "Checking for atlas updates...";
                Atlas update = Atlas.Update(folder, cached == null ? "" : cached.Digest,
                    () => Stopped, text => Status = text);
                if (update != null) Install(update);
                Status = "Atlas up to date";
            }
            catch (Exception e)
            {
                if (Stopped) return;
                Failed = !Ready;
                Status = Ready ? "Using cached atlas. Update unavailable." :
                    e is HttpListenerException ? "Cannot open port 26774. Check the network adapter." :
                    "Atlas unavailable. Check your connection or install the offline bundle.";
                Console.WriteLine("Bleakrock tablet: " + e.Message);
            }
        }

        private void Install(Atlas next)
        {
            Atlas old;
            lock (gate)
            {
                if (Stopped) { next.Dispose(); return; }
                old = atlas;
                atlas = next;
                if (listener == null)
                {
                    listener = new HttpListener();
                    listener.Prefixes.Add(Origin + "/");
                    listener.Start();
                    bridge.Listen(listener, this);
                    Ready = true;
                }
            }
            if (old != null)
            {
                old.Dispose();
                // The cache owns only verified, content-addressed archives.
                try { File.Delete(old.Filename); }
                catch (IOException) { }
            }
        }

        public bool Accept(HttpListenerRequest req)
        {
            return !Stopped && req.Headers["Host"] == Origin.Substring(7) &&
                req.LocalEndPoint.Address.Equals(network.Address) && network.Contains(req.RemoteEndPoint.Address);
        }

        public void Serve(HttpListenerRequest request, HttpListenerResponse response)
        {
            Atlas current;
            lock (gate) current = atlas;
            if (Stopped || current == null) { response.StatusCode = 503; return; }
            current.Serve(request, response);
        }

        public void Dispose()
        {
            lock (gate)
            {
                Stopped = true;
                Ready = false;
                if (listener != null) listener.Close();
                if (atlas != null) atlas.Dispose();
            }
            bridge.StopLan();
        }
    }
}
