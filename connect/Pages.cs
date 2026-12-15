using System;
using System.IO;
using System.Runtime.InteropServices;

namespace Bleakrock
{
    // Use Windows' HTTPS and certificate validation. TLS isn't available on
    // every Unity Mono build. The only remote origin is the atlas' Pages site.
    internal static class Pages
    {
        private const string Lib = "winhttp.dll";
        private const uint Secure = 0x00800000, RedirectPolicy = 88, NumericStatus = 0x20000013;

        [DllImport(Lib, CharSet=CharSet.Unicode, ExactSpelling=true)]
        private static extern IntPtr WinHttpOpen(string agent, uint access, string proxy, string bypass, uint flags);
        [DllImport(Lib, CharSet=CharSet.Unicode, ExactSpelling=true)]
        private static extern IntPtr WinHttpConnect(IntPtr session, string host, ushort port, uint reserved);
        [DllImport(Lib, CharSet=CharSet.Unicode, ExactSpelling=true)]
        private static extern IntPtr WinHttpOpenRequest(IntPtr server, string method, string path,
            string version, string referer, IntPtr accept, uint flags);
        [DllImport(Lib)]
        private static extern bool WinHttpSetTimeouts(IntPtr handle, int dns, int connect, int send, int receive);
        [DllImport(Lib)]
        private static extern bool WinHttpSetOption(IntPtr handle, uint option, ref uint value, uint length);
        [DllImport(Lib)]
        private static extern bool WinHttpSendRequest(IntPtr request, IntPtr headers, int headerLength,
            IntPtr body, int bodyLength, int length, UIntPtr context);
        [DllImport(Lib)]
        private static extern bool WinHttpReceiveResponse(IntPtr request, IntPtr reserved);
        [DllImport(Lib)]
        private static extern bool WinHttpQueryHeaders(IntPtr request, uint info, IntPtr name,
            out uint status, ref uint size, IntPtr index);
        [DllImport(Lib)]
        private static extern bool WinHttpReadData(IntPtr request, [Out] byte[] buffer, int length, out int read);
        [DllImport(Lib)]
        private static extern bool WinHttpCloseHandle(IntPtr handle);

        public static void Download(string resource, Stream output, int limit, Func<bool> stopped)
        {
            IntPtr none = IntPtr.Zero, connection = none, request = none;
            IntPtr session = WinHttpOpen("BleakrockConnect/0.3", 4, null, null, 0);
            if (session == none) throw new IOException("Cannot start WinHTTP.");
            try
            {
                if (!WinHttpSetTimeouts(session,5000,8000,10000,15000))
                    throw new IOException("Cannot configure WinHTTP.");
                connection = WinHttpConnect(session,"riscfuture.github.io",443,0);
                if (connection == none) throw new IOException("Cannot connect to Pages.");
                request = WinHttpOpenRequest(connection,"GET","/bleakrock-charts/"+resource,null,null,none,Secure);
                uint neverRedirect = 0, size = 4, status;
                if (request == none || !WinHttpSetOption(request,RedirectPolicy,ref neverRedirect,4) ||
                    !WinHttpSendRequest(request,none,0,none,0,0,UIntPtr.Zero) ||
                    !WinHttpReceiveResponse(request,none) ||
                    !WinHttpQueryHeaders(request,NumericStatus,none,out status,ref size,none))
                    throw new IOException("Could not check the published atlas.");
                if (status != 200) throw new IOException("Pages returned HTTP " + status + ".");
                var buffer = new byte[65536];
                while (!stopped())
                {
                    int count;
                    if (!WinHttpReadData(request,buffer,buffer.Length,out count)) throw new IOException("Download interrupted.");
                    if (count == 0) return;
                    if (output.Length + count > limit) throw new InvalidDataException("Atlas exceeds size limit.");
                    output.Write(buffer,0,count);
                }
                throw new OperationCanceledException();
            }
            finally
            {
                if (request != none) WinHttpCloseHandle(request);
                if (connection != none) WinHttpCloseHandle(connection);
                WinHttpCloseHandle(session);
            }
        }
    }
}
