using System;
using System.Text;

namespace Bleakrock
{
    // A private IPv4 URL fits in one version 2-L QR block. Use byte mode,
    // a fixed mask (0), 34 data codewords and 10 Reed-Solomon check words.
    // No remote QR service or additional runtime assemblies are needed.
    internal static class TabletQr
    {
        public const int Size = 25;
        private static int Multiply(int a, int b)
        {
            int result = 0;
            for (; b != 0; b >>= 1)
            {
                if ((b & 1) != 0) result ^= a;
                a <<= 1;
                if (a >= 256) a ^= 0x11D;
            }
            return result;
        }

        private static int[] Words(string url)
        {
            if (url.Length > 32) throw new ArgumentException("Tablet address too long.");
            var data = new int[44];
            data[0] = 0x40 | (url.Length >> 4);
            data[1] = (url.Length & 15) << 4;
            int i = 1;
            foreach (byte b in Encoding.ASCII.GetBytes(url))
            {
                data[i++] |= b >> 4;
                data[i] = (b & 15) << 4;
            }
            for (int pad = 0; ++i < 34; pad++) data[i] = pad % 2 == 0 ? 236 : 17;

            int[] polynomial = {1,216,194,159,111,199,94,95,113,157,193};
            int[] remainder = (int[])data.Clone();
            for (i = 0; i < 34; i++)
            {
                int factor = remainder[i];
                for (int j = 0; j <= 10; j++) remainder[i+j] ^= Multiply(polynomial[j], factor);
            }
            Array.Copy(remainder, 34, data, 34, 10);
            return data;
        }

        public static bool[,] Encode(string url)
        {
            var cells = new bool[Size, Size];
            var reserved = new bool[Size, Size];
            Action<int,int,bool> set = (x,y,dark) => { cells[x,y] = dark; reserved[x,y] = true; };
            for (int i = 0; i < Size; i++)
            {
                set(6,i,i%2 == 0);
                set(i,6,i%2 == 0);
            }
            Action<int,int,int> target = (cx,cy,r) => {
                for (int y = Math.Max(cy-r,0); y <= Math.Min(cy+r,Size-1); y++)
                    for (int x = Math.Max(cx-r,0); x <= Math.Min(cx+r,Size-1); x++)
                    {
                        int dist = Math.Max(Math.Abs(x-cx), Math.Abs(y-cy));
                        set(x,y, r == 2 ? dist != 1 : dist != 2 && dist != 4);
                    }
            };
            target(3,3,4);
            target(21,3,4);
            target(3,21,4);
            target(18,18,2);
            for (int i = 0; i < 15; i++)
            {
                bool bit = (0x77C4 & (1 << i)) != 0;
                if (i < 8) set(8,i < 6 ? i : i+1,bit);
                else set(i == 8 ? 7 : 14-i,8,bit);
                if (i < 8) set(24-i,8,bit);
                else set(8,10+i,bit);
            }
            set(8,17,true);
            int[] data = Words(url);
            int index = 0;
            bool up = true;
            for (int right = 24; right > 0; right -= 2)
            {
                if (right == 6) right--;
                for (int row = 0; row < Size; row++)
                    for (int x = right; x >= right-1; x--)
                    {
                        int y = up ? 24-row : row;
                        if (reserved[x,y]) continue;
                        bool bit = index < 352 && ((data[index/8] >> (7-index%8)) & 1) != 0;
                        cells[x,y] = bit ^ ((x+y)%2 == 0);
                        index++;
                    }
                up = !up;
            }
            return cells;
        }
    }
}
