using System;
using System.IO;
using System.Net;
using Bleakrock;

// Built with the same connector sources as the mod, without Unity or a socket.
internal static class TabletCheck
{
    public static void Main(string[] args)
    {
        var network = new Subnet(IPAddress.Parse("192.168.1.8"), IPAddress.Parse("255.255.252.0"));
        if (!network.Contains(IPAddress.Parse("192.168.3.20"))) throw new Exception("Missing local peer");
        foreach (string other in new[] { "192.168.4.1", "10.0.0.1", "127.0.0.1", "192.169.1.1", "::1" })
            if (network.Contains(IPAddress.Parse(other))) throw new Exception("Nonlocal peer: " + other);
        using (new Atlas(args[0], args[1])) {}
        try
        {
            using (new Atlas(args[0], new string('0',64))) {}
            throw new Exception("Invalid checksum accepted");
        }
        catch (InvalidDataException) {}
        var qr = TabletQr.Encode("http://10.0.0.1:26774/");
        using (var output = Console.OpenStandardOutput())
            for (int y=-4;y<29;y++)
                for (int x=-4;x<29;x++)
                    output.WriteByte((byte)(x>=0 && x<25 && y>=0 && y<25 && qr[x,y] ? 1 : 0));
    }
}
