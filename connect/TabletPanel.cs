using System;
using System.Collections.Generic;
using System.IO;
using UnityEngine;

namespace Bleakrock
{
    // F7 works on the main and pause menus where the game releases the cursor.
    internal sealed class TabletPanel : IDisposable
    {
        private readonly Bridge bridge;
        private readonly string folder;
        private TabletHost host;
        private Texture2D qr;
        private bool visible;
        private int selected;
        private List<Subnet> choices = new List<Subnet>();
        private string error;

        public TabletPanel(Bridge bridge)
        {
            this.bridge = bridge;
            folder = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                                  "Bleakrock Connect");
        }

        private void Toggle()
        {
            visible = !visible;
            if (!visible || host != null) return;
            selected = 0;
            error = null;
            try { choices = Subnet.Available(); }
            catch (Exception e) { choices.Clear(); error = e.Message; }
        }

        private void Enable()
        {
            host = new TabletHost(bridge, choices[selected], folder);
            bool[,] bits = TabletQr.Encode(host.Origin + "/");
            const int n = TabletQr.Size + 8;
            qr = new Texture2D(n,n,TextureFormat.RGBA32,false);
            qr.filterMode = FilterMode.Point;
            qr.wrapMode = TextureWrapMode.Clamp;
            for (int y = 0; y < n; y++)
                for (int x = 0; x < n; x++)
                {
                    bool black = x >= 4 && x < n-4 && y >= 4 && y < n-4 && bits[x-4,y-4];
                    qr.SetPixel(x,n-y-1,black ? Color.black : Color.white);
                }
            qr.Apply(false, true);
        }

        public void Dispose()
        {
            if (host != null) host.Dispose();
            host = null;
            if (qr != null) UnityEngine.Object.Destroy(qr);
            qr = null;
        }

        public void Draw()
        {
            Event ev = Event.current;
            var request = bridge.Pending;
            if (ev.type == EventType.KeyDown)
            {
                if (ev.keyCode == KeyCode.F7) { Toggle(); ev.Use(); }
                else if (request != null && ev.keyCode == KeyCode.F8) { bridge.Approve(request); ev.Use(); return; }
                else if (request != null && ev.keyCode == KeyCode.F6) { bridge.Revoke(request); ev.Use(); return; }
            }
            if (request == null && !visible) return;
            var matrix = GUI.matrix;
            var previousDepth = GUI.depth;
            float scale = Mathf.Clamp(Mathf.Min(Screen.height / 860f, Screen.width / 670f), .55f, 2f);
            GUI.depth = -100;
            GUI.matrix = Matrix4x4.TRS(Vector3.zero,Quaternion.identity,new Vector3(scale,scale,1));
            try
            {
                float left = (Screen.width / scale - 620) / 2;
                var title = new GUIStyle(GUI.skin.label) {fontSize=20, fontStyle=FontStyle.Bold};
                var text = new GUIStyle(GUI.skin.label) {fontSize=16, wordWrap=true};
                var button = new GUIStyle(GUI.skin.button) {fontSize=16};
                if (request != null)
                {
                    Background(new Rect(left,12,620,100));
                    GUI.Label(new Rect(left+18,19,585,29),"Bleakrock Connect    /    " + request.Label, title);
                    GUI.Label(new Rect(left+18,48,585,58),
                        "Check this device and code before sharing aircraft, weather and airport data.\nF8   Approve                 F6   Decline", text);
                }
                if (!visible) return;
                var devices = bridge.Devices;
                float y = 128;
                Background(new Rect(left,y,620,332+devices.Length*39));
                float x0 = left+18;
                GUI.Label(new Rect(x0,y+12,420,34),"Bleakrock Connect    /    Tablet access",title);
                if (GUI.Button(new Rect(left+493,y+10,109,32),"Close   F7",button)) visible = false;
                if (host == null)
                {
                    GUI.Label(new Rect(x0,y+64,582,70),
                        "Use a trusted home network. Anyone on this subnet can open the charts. Telemetry needs your F8 approval. HTTP traffic is unencrypted.",text);
                    if (choices.Count == 0)
                        GUI.Label(new Rect(x0,y+150,578,100),error ?? "No private IPv4 network found. Connect to your home network and reopen this panel.",text);
                    else
                    {
                        GUI.Label(new Rect(x0,y+146,310,32),"PC address     " + choices[selected].Address,text);
                        if (choices.Count > 1 && GUI.Button(new Rect(x0+315,y+142,185,34),"Next address",button))
                            selected = (selected+1)%choices.Count;
                        if (GUI.Button(new Rect(x0,y+196,235,42),"Enable network access",button)) Enable();
                    }
                }
                else
                {
                    if (host.Ready) GUI.DrawTexture(new Rect(x0,y+60,198,198),qr);
                    float start = x0 + (host.Ready ? 218 : 0);
                    if (host.Ready)
                    {
                        GUI.Label(new Rect(start,y+60,365,29),"Scan or open in Safari",title);
                        GUI.Label(new Rect(start,y+96,365,30),host.Origin+"/",text);
                        GUI.Label(new Rect(start,y+129,360,48),"Tap Connect, compare codes, then press F8 on this PC.",text);
                    }
                    GUI.Label(new Rect(start,y+(host.Ready ? 178 : 72),360,92),host.Status,text);
                    if (GUI.Button(new Rect(start,y+228,215,35),host.Failed ? "Back" : "Disable network access",button))
                        Dispose();
                }
                GUI.Label(new Rect(x0,y+282,580,32),"Approved devices    /    " + devices.Length,title);
                for (int i=0; i<devices.Length; i++)
                {
                    float row = y+320+i*39;
                    GUI.Label(new Rect(x0,row,440,32),devices[i].Label,text);
                    if (GUI.Button(new Rect(left+472,row,130,31),"Disconnect",button)) bridge.Revoke(devices[i]);
                }
            }
            finally { GUI.matrix = matrix; GUI.depth = previousDepth; }
        }

        private static void Background(Rect bounds)
        {
            var color = GUI.color;
            GUI.color = new Color(.04f,.11f,.21f,.98f);
            GUI.DrawTexture(bounds,Texture2D.whiteTexture);
            GUI.color = color;
        }
    }
}
