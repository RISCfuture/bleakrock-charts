using System;
using System.Globalization;
using MelonLoader;
using UnityEngine;

[assembly: MelonInfo(typeof(Bleakrock.Connect), "Bleakrock Connect", "0.3.0", "Bleakrock Charts")]
[assembly: MelonGame("Mythwright", "Deadstick - Bush Pilot Simulator")]

namespace Bleakrock
{
    public sealed class Connect : MelonMod
    {
        private Bridge bridge;
        private TabletPanel tablet;
        private float nextSample, nextEnvironment;
        private int revision;
        private bool warnedEnvironment, warnedExtra;
        private bool warned;

        public override void OnInitializeMelon()
        {
            try
            {
                bridge = new Bridge();
                tablet = new TabletPanel(bridge);
                LoggerInstance.Msg("F7 opens tablet access (off by default).");
                LoggerInstance.Msg("Listening on " + Bridge.Prefix + " (read-only, pairing required)");
            }
            catch (Exception e)
            {
                LoggerInstance.Error("Cannot start telemetry: " + e.Message);
            }
        }

        public override void OnDeinitializeMelon()
        {
            if (tablet != null) tablet.Dispose();
            tablet = null;
            if (bridge != null) bridge.Dispose();
            bridge = null;
        }

        public override void OnGUI()
        {
            if (tablet != null) tablet.Draw();
        }

        // Game objects stay on the main thread. The HTTP worker only sees copies.
        public override void OnUpdate()
        {
            if (bridge == null || Time.realtimeSinceStartup < nextSample) return;
            nextSample = Time.realtimeSinceStartup + 0.1f;
            if (!bridge.Active) { nextEnvironment = 0; return; }
            try
            {
                string packet = Sample();
                if (packet == null) nextEnvironment = 0;
                bridge.Publish(packet);
                warned = false;
            }
            catch (Exception e)
            {
                bridge.Publish(null);
                if (!warned) LoggerInstance.Warning("Sampling suspended: " + e.GetType().Name + ": " + e.Message);
                warned = true;
            }
        }

        private void UpdateEnvironment()
        {
            try
            {
                LiveWeather.OnUpdate();
                if (Time.realtimeSinceStartup < nextEnvironment) return;
                nextEnvironment = Time.realtimeSinceStartup + 5f;
                string weather = LiveWeather.Sample();
                string airports = Instruments.Airports();
                bridge.PublishEnvironment("{\"v\":1,\"weather\":" + (weather ?? "null") +
                    ",\"airports\":" + (airports ?? "{}") + "}");
                revision++;
                warnedEnvironment = false;
            }
            catch (Exception e)
            {
                if (!warnedEnvironment) LoggerInstance.Warning("Environment unavailable: " + e.Message);
                warnedEnvironment = true;
            }
        }

        private string Sample()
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
            // Deadstick advects the airborne transform separately from the rigidbody.
            Vector3 v = plane.GetVelocityWorldFrame();
            float msl = t.position.y - ocean.transform.position.y;
            float heading = Mathf.Repeat(Mathf.Atan2(t.forward.x, t.forward.z) * Mathf.Rad2Deg, 360f);
            if (float.IsNaN(position.sqrMagnitude + v.sqrMagnitude + heading + msl) ||
                float.IsInfinity(position.sqrMagnitude + v.sqrMagnitude + heading + msl)) return null;
            UpdateEnvironment();
            string extra = null;
            try { extra = Instruments.AircraftData(plane); warnedExtra = false; }
            catch (Exception e)
            {
                if (!warnedExtra) LoggerInstance.Warning("Instruments unavailable: " + e.Message);
                warnedExtra = true;
            }
            return string.Format(CultureInfo.InvariantCulture,
                "{{\"v\":1,\"state\":\"ready\",\"x\":{0:F2},\"z\":{1:F2},\"altitudeM\":{2:F2}," +
                "\"eastMps\":{3:F3},\"northMps\":{4:F3},\"upMps\":{5:F3},\"heading\":{6:F2}," +
                "\"paused\":{7},\"onFoot\":{8},\"environment\":{9},\"extra\":{10}}}",
                position.x, position.z, msl, v.x, v.z, v.y, heading,
                GameTime.paused || Time.timeScale == 0 ? "true" : "false", p.IsPlayerOnFoot() ? "true" : "false",
                revision, extra ?? "{}");
        }
    }
}
