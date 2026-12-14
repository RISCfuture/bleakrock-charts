using System;
using System.Globalization;
using MelonLoader;
using UnityEngine;

[assembly: MelonInfo(typeof(Bleakrock.Connect), "Bleakrock Connect", "0.1.0", "Bleakrock Charts")]
[assembly: MelonGame("Mythwright", "Deadstick - Bush Pilot Simulator")]

namespace Bleakrock
{
    public sealed class Connect : MelonMod
    {
        private Bridge bridge;
        private float nextSample;
        private bool warned;

        public override void OnInitializeMelon()
        {
            try
            {
                bridge = new Bridge();
                LoggerInstance.Msg("Listening on " + Bridge.Prefix + " (read-only, pairing required)");
            }
            catch (Exception e)
            {
                LoggerInstance.Error("Cannot start telemetry: " + e.Message);
            }
        }

        public override void OnDeinitializeMelon()
        {
            if (bridge != null) bridge.Dispose();
            bridge = null;
        }

        public override void OnGUI()
        {
            if (bridge == null) return;
            string origin = bridge.PendingOrigin;
            if (origin == null) return;
            if (Event.current.type == EventType.KeyDown && Event.current.keyCode == KeyCode.F8)
            {
                bridge.Approve(origin);
                Event.current.Use();
                return;
            }
            float width = Mathf.Min(570, Screen.width - 16);
            var style = new GUIStyle(GUI.skin.box);
            style.fontSize = 18;
            style.alignment = TextAnchor.MiddleCenter;
            GUI.depth = -100;
            GUI.Box(new Rect((Screen.width - width) / 2, 24, width, 82),
                "Bleakrock Connect   /   " + origin + "\nPress F8 to share aircraft telemetry for this session.", style);
        }

        // Game objects stay on the main thread. The HTTP worker only sees copies.
        public override void OnUpdate()
        {
            if (bridge == null || Time.realtimeSinceStartup < nextSample) return;
            nextSample = Time.realtimeSinceStartup + 0.1f;
            if (!bridge.Active) return;
            try
            {
                bridge.Publish(Sample());
                warned = false;
            }
            catch (Exception e)
            {
                bridge.Publish(null);
                if (!warned) LoggerInstance.Warning("Sampling suspended: " + e.GetType().Name + ": " + e.Message);
                warned = true;
            }
        }

        private static string Sample()
        {
            Player p = Player.LocalPlayer;
            if (p == null || !p.IsPlayerReady() || p.IsRestoringSave()) return null;
            Aircraft plane = p.GetPlayerAircraft();
            if (plane == null || !plane.gameObject.activeInHierarchy) return null;
            World world = World.GetWorld();
            GameObject ocean = World.GetOcean();
            Rigidbody body = plane.GetRigidbody();
            if (world == null || ocean == null || body == null) return null;
            Transform t = plane.transform;
            Vector3 position = t.position - world.transform.position;
            Vector3 v = body.linearVelocity;
            float msl = t.position.y - ocean.transform.position.y;
            float heading = Mathf.Repeat(Mathf.Atan2(t.forward.x, t.forward.z) * Mathf.Rad2Deg, 360f);
            if (float.IsNaN(position.sqrMagnitude + v.sqrMagnitude + heading + msl) ||
                float.IsInfinity(position.sqrMagnitude + v.sqrMagnitude + heading + msl)) return null;
            return string.Format(CultureInfo.InvariantCulture,
                "{{\"v\":1,\"state\":\"ready\",\"x\":{0:F2},\"z\":{1:F2},\"altitudeM\":{2:F2}," +
                "\"eastMps\":{3:F3},\"northMps\":{4:F3},\"upMps\":{5:F3},\"heading\":{6:F2}," +
                "\"paused\":{7},\"onFoot\":{8}}}", position.x, position.z, msl, v.x, v.z, v.y, heading,
                GameTime.paused || Time.timeScale == 0 ? "true" : "false", p.IsPlayerOnFoot() ? "true" : "false");
        }
    }
}
