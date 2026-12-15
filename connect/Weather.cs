using System;
using System.Collections.Generic;
using System.Reflection;
using System.Threading;
using Newtonsoft.Json;
using UnityEngine;
using UnityEngine.Rendering;

namespace Bleakrock
{
    // Unity objects and native GPU buffers are read on the game thread only.
    // The chart receives a snapshot of primitive measurements, never game objects.
    internal static class LiveWeather
    {
        private const float Knots = 3600f / 1852f;
        private const int TextureSize = 2048, GridSize = 512, Scale = TextureSize / GridSize;
        private const BindingFlags Private = BindingFlags.Instance | BindingFlags.NonPublic;
        private static readonly FieldInfo Radius = typeof(CloudMetarCalculation).GetField("searchRadius", Private);
        private static readonly FieldInfo Threshold = typeof(CustomCloudController).GetField("isCloudThreshold", Private);
        private static readonly FieldInfo Particles = typeof(LightningController).GetField("lightningParticle", Private);

        private static float? Number(float value)
        {
            return float.IsNaN(value) || float.IsInfinity(value) ? (float?)null : value;
        }

        private static float? Read(AnimationCurve curve, float time)
        {
            return curve == null || curve.length < 2 ? null : Number(curve.Evaluate(time));
        }

        private static object[] Keys(AnimationCurve curve)
        {
            if (curve == null || curve.length < 2) return null;
            Keyframe[] keys = curve.keys;
            object[] result = new object[keys.Length];
            for (int i = 0; i < keys.Length; ++i)
            {
                var k = keys[i];
                if (!Number(k.time).HasValue || !Number(k.value).HasValue ||
                    !Number(k.inTangent).HasValue || !Number(k.outTangent).HasValue) return null;
                result[i] = new { k.time, k.value, k.inTangent, k.outTangent };
            }
            return result;
        }

        private static object Cloud(RegionalCloudData data)
        {
            if (data == null) return null;
            return new {
                AerosolDensity = Number(data.AerosolDensity), RainIntensity = Number(data.RainIntensity),
                sky = data.Metar.ToString(), data.LightningEnabled, LightingFrequency = Number(data.LightingFrequency)
            };
        }

        private static object Region(MapRegion region, float day, bool scripted)
        {
            var data = region.GetRegionalTemperatureData();
            var wind = region.GetRegionalWeatherDatas();
            var clouds = region.GetRegionCloudData();
            var heat = region.sourceHeatPoint;
            var next = wind.GetNextDayRegionalWindData();
            return new {
                name = region.name, heat.x, heat.y, heat.z,
                baseC = Read(data.currentDayTimeTemperature, day),
                humidity = Read(data.currentDayRelativeHumidity, day),
                dewC = Read(data.currentDayDewPoint, day),
                kt = Number(wind.GetRegionalWindSpeed() * Knots),
                nextKt = !scripted && next.minWindSpeed == next.maxWindSpeed ? Number(next.maxWindSpeed * Knots) : null,
                cloud = clouds != null && clouds.HasLiveCloudData() ? Cloud(clouds.GetLiveCloudData()) : null,
                nextCloud = scripted || clouds == null ? null : Cloud(clouds.GetRegionalNextDayCloudData()),
                temperature = Keys(data.currentDayTimeTemperature), rh = Keys(data.currentDayRelativeHumidity),
                dew = Keys(data.currentDayDewPoint),
                nextTemperature = scripted ? null : Keys(data.nextDayTimeTemperature),
                nextRh = scripted ? null : Keys(data.nextDayRelativeHumidity),
                nextDew = scripted ? null : Keys(data.nextDayDewPoint)
            };
        }

        private static bool Station(Airport a)
        {
            return a != null && a.Identifier >= AirportIdentifiers.ALPHA &&
                a.Identifier <= AirportIdentifiers.ALPHA_HOTEL && a.GetWeatherStation() != null;
        }

        private static object AirportWeather(Airport a, WeatherController weather, Vector3 origin, Frame frame, bool scripted)
        {
            var position = a.transform.position;
            var grid = position - origin;
            var station = a.GetWeatherStation();
            var wind = weather.windController.CalculateWindAtLocation(position).GetWindDirectionVector3();
            string sky = null, nextSky = null;
            if (frame != null) frame.skies.TryGetValue((int)a.Identifier, out sky);
            var clouds = weather.customCloudController;
            if (!scripted && clouds != null && clouds.CloudMetarCalculation != null)
            {
                // Tomorrow's sky is a day-level category. It has no forecast base.
                try {
                    nextSky = clouds.CloudMetarCalculation.CalculateTAFCloudCoverage(
                        clouds.GetCurrentPixelCoord(position)).ToString();
                }
                catch (NullReferenceException) { /* The region's next day has not been generated. */ }
            }
            return new {
                name = a.name, grid.x, grid.z, east = Number(wind.x * Knots), north = Number(wind.z * Knots),
                MetarIssuedTime = Number(station.MetarIssuedTime), LastValidTime = Number(station.LastValidTime),
                discovered = a.Discovered, sky, nextSky, baseM = frame == null ? null : Number(frame.baseM)
            };
        }

        // Only observe the game's own visible, local lightning effects. The game
        // spawns these near the camera, so absence of a point says nothing about
        // conditions elsewhere. UTC and the accelerated game calendar both jump.
        private sealed class Strike
        {
            public uint seed;
            public float born, x, z;
        }
        private static readonly List<Strike> recent = new List<Strike>();
        private static readonly ParticleSystem.Particle[] readings = new ParticleSystem.Particle[64];

        private static void ObserveLightning(WeatherController weather, Vector3 origin)
        {
            var precipitation = weather.precipitationController;
            if (Particles == null || precipitation == null || precipitation.lightningController == null) return;
            var system = Particles.GetValue(precipitation.lightningController) as ParticleSystem;
            if (system == null || system.particleCount == 0) return;
            int count = system.GetParticles(readings);
            for (int i = 0; i < count; i++)
            {
                var particle = readings[i];
                float age = particle.startLifetime - particle.remainingLifetime;
                if (age < 0 || age > 0.3f) continue;
                float born = Time.time - age;
                bool seen = false;
                foreach (var s in recent)
                    if (s.seed == particle.randomSeed && Math.Abs(s.born - born) < 0.5f) { seen = true; break; }
                if (seen) continue;
                Vector3 pos = particle.position;
                if (system.main.simulationSpace == ParticleSystemSimulationSpace.Local)
                    pos = system.transform.TransformPoint(pos);
                else if (system.main.simulationSpace != ParticleSystemSimulationSpace.World) continue;
                pos -= origin;
                if (recent.Count >= 128) recent.RemoveAt(0);
                recent.Add(new Strike { seed = particle.randomSeed, born = born, x = pos.x, z = pos.z });
            }
        }

        private struct Target
        {
            public int id, x, y;
        }

        private sealed class Frame
        {
            public float at, elapsed, baseM, topM;
            public float? threshold;
            public int dx, dy, radius, generation;
            public List<Target> stations = new List<Target>();
            public Dictionary<int,string> skies = new Dictionary<int,string>();
            public string cloud, rain;
        }

        // Match CloudMetarCalculation: a circular mean over the cropped native
        // texture, not over the coarser display grid. Invalid reads mean unknown.
        private static string Coverage(Color32[] image, Target p, int radius)
        {
            if (radius < 1 || radius > TextureSize / 2) return null;
            int left = Math.Max(0, p.x - radius), right = Math.Min(TextureSize, p.x + radius);
            int bottom = Math.Max(0, p.y - radius), top = Math.Min(TextureSize, p.y + radius);
            float cx = (left + right) / 2f, cy = (bottom + top) / 2f;
            float sum = 0;
            int count = 0;
            for (int y = bottom; y < top; y++)
                for (int x = left; x < right; x++)
                {
                    if ((y-cy)*(y-cy) + (x-cx)*(x-cx) > radius * radius) continue;
                    sum += image[y * TextureSize + x].r / 255f;
                    count++;
                }
            if (count == 0) return null;
            float coverage = sum / count;
            return coverage <= .05f ? "CLR" : coverage <= .15f ? "FEW" :
                coverage <= .25f ? "SCT" : coverage <= .35f ? "BKN" : "OVC";
        }

        // Texture coordinates are world pixel minus movementOffset. Emit
        // south-to-north rows over [-128 km, +128 km] on both grid axes.
        private static void ProcessTexture(Frame frame, Color32[] image)
        {
            foreach (var station in frame.stations)
                frame.skies[station.id] = Coverage(image, station, frame.radius);
            byte[] cloud = new byte[GridSize * GridSize], rain = new byte[cloud.Length];
            const int area = Scale * Scale;
            for (int y = 0; y < GridSize; y++)
                for (int x = 0; x < GridSize; x++)
                {
                    int red = 0, blue = 0;
                    for (int j = 0; j < Scale; ++j)
                    {
                        int row = ((y * Scale + j - frame.dy) & (TextureSize - 1)) * TextureSize;
                        for (int i = 0; i < Scale; ++i)
                        {
                            var color = image[row + ((x * Scale + i - frame.dx) & (TextureSize - 1))];
                            red += color.r;
                            blue += color.b;
                        }
                    }
                    int index = y * GridSize + x;
                    cloud[index] = (byte)((red + area / 2) / area);
                    rain[index] = (byte)((blue + area / 2) / area);
                }
            frame.cloud = Convert.ToBase64String(cloud);
            frame.rain = Convert.ToBase64String(rain);
        }

        private static volatile Frame completed;
        private static volatile bool pending;
        private static Color32[] pixels;
        private static int epoch;
        private static float nextImage, lastPoll = -100, lastDay;
        private static World lastWorld;

        // Read once for all stations and overlays. A pending read never blocks
        // Unity or creates a second job. The callback owns the native data for
        // only one frame, so copy it before dispatching all averaging work.
        private static void RequestTexture(World world, CustomCloudController controller)
        {
            if (controller == null || pending || !SystemInfo.supportsAsyncGPUReadback) return;
            var source = controller.GetCloudTexture();
            if (source == null || !source.IsCreated() || source.width != TextureSize || source.height != TextureSize
                || source.updateCount == 0) return;
            var volume = controller.GetVolumetricClouds();
            if (volume == null) return;
            var frame = new Frame {
                at = Time.realtimeSinceStartup, elapsed = GameTime.ElapsedTime, generation = epoch,
                dx = controller.movementOffset.x, dy = controller.movementOffset.y,
                baseM = volume.bottomAltitude.value,
                topM = volume.bottomAltitude.value + volume.altitudeRange.value,
                threshold = Threshold == null ? null : Number((float)Threshold.GetValue(controller))
            };
            if (!Number(frame.baseM).HasValue || !Number(frame.topM).HasValue || frame.topM <= frame.baseM) return;
            if (controller.CloudMetarCalculation != null && Radius != null)
            {
                frame.radius = (int)Radius.GetValue(controller.CloudMetarCalculation);
                foreach (var a in world.GetAirportsInWorld())
                {
                    if (!Station(a)) continue;
                    var p = controller.GetCurrentPixelCoord(a.transform.position);
                    frame.stations.Add(new Target {id = (int)a.Identifier, x = p.x - frame.dx, y = p.y - frame.dy});
                }
            }

            pending = true;
            try
            {
                AsyncGPUReadback.Request(source, 0, delegate(AsyncGPUReadbackRequest request)
                {
                    bool queued = false;
                    try
                    {
                        if (frame.generation != epoch || request.hasError) return;
                        var native = request.GetData<Color32>();
                        if (native.Length != TextureSize * TextureSize) return;
                        if (pixels == null) pixels = new Color32[native.Length];
                        native.CopyTo(pixels);
                        queued = ThreadPool.QueueUserWorkItem(delegate
                        {
                            try
                            {
                                ProcessTexture(frame, pixels);
                                completed = frame;
                            }
                            catch (Exception) { completed = null; }
                            finally { pending = false; }
                        });
                    }
                    catch (Exception) { completed = null; }
                    finally { if (!queued) pending = false; }
                });
            }
            catch (Exception) { pending = false; throw; }
        }

        // Called at the aircraft sample rate while paired. Drop previous-session
        // measurements on new game/load, sleep, clock rewind or prolonged gaps.
        internal static void OnUpdate()
        {
            var world = World.GetWorld();
            var player = Player.LocalPlayer;
            var weather = WeatherController.Get();
            float now = Time.realtimeSinceStartup;
            if (player == null || !player.IsPlayerReady() || player.IsRestoringSave() || world == null || weather == null)
            {
                lastPoll = -100;
                return;
            }
            float day = GameTime.ElapsedTime;
            if (lastWorld != world || now - lastPoll > 8f || day < lastDay || day - lastDay > .01f)
            {
                epoch++;
                lastWorld = world;
                completed = null;
                recent.Clear();
                nextImage = 0;
            }
            lastPoll = now;
            lastDay = day;
            while (recent.Count > 0 && Time.time - recent[0].born > 120f) recent.RemoveAt(0);
            try { ObserveLightning(weather, world.transform.position); }
            catch (Exception) { recent.Clear(); }
            if (now < nextImage || pending) return;
            nextImage = now + 2f;
            try { RequestTexture(world, weather.customCloudController); }
            catch (Exception) { completed = null; }
        }

        private static float? Tuning(Wind wind, string name)
        {
            var field = typeof(Wind).GetField(name, Private);
            return field == null ? null : Number((float)field.GetValue(wind));
        }

        internal static string Sample()
        {
            var world = World.GetWorld();
            var player = Player.LocalPlayer;
            var weather = WeatherController.Get();
            if (player == null || !player.IsPlayerReady() || player.IsRestoringSave() ||
                world == null || weather == null || weather.windController == null) return null;
            float elapsed = GameTime.ElapsedTime;
            var frame = completed;
            if (frame != null && (frame.generation != epoch || Time.realtimeSinceStartup - frame.at > 6f ||
                elapsed < frame.elapsed || elapsed - frame.elapsed > .01f)) frame = null;
            var grid = frame == null ? null : new {
                width = GridSize, height = GridSize, frame.baseM, frame.topM, frame.threshold,
                frame.cloud, frame.rain, frame.elapsed
            };
            var overrideWind = weather.windController.GetWindInput() != WindInput.Generated;
            var isScripted = overrideWind || (weather.weatherRailRoad != null && weather.weatherRailRoad.WeatherRailRoadActive());
            var vector = weather.windController.GetLivePlayerWindInfo().GetWindDirectionVector3();
            var scripted = !overrideWind ? null : new { east = Number(vector.x * Knots), north = Number(vector.z * Knots) };
            var regions = new List<object>();
            var airports = new List<object>();
            var strikes = new List<object>();
            foreach (var r in world.GetMapRegions())
                if (r != null && !r.isOceanRegion && r.GetRegionalWeatherDatas() != null)
                    regions.Add(Region(r, GameTime.GetCurrentTime(), isScripted));
            foreach (var a in world.GetAirportsInWorld())
                if (Station(a)) airports.Add(AirportWeather(a, weather, world.transform.position, frame, isScripted));
            foreach (var s in recent)
                strikes.Add(new { s.x, s.z, ageSeconds = Math.Max(0f, Time.time - s.born) });
            var wind = weather.wind;
            var turbulence = wind == null ? null : new {
                windSpeedRollOff = Tuning(wind, "WindSpeedRollOff"), heightRollOff = Tuning(wind, "HeightRollOff"),
                blendWindMaxHeight = Tuning(wind, "blendWindMaxHeight"), maxGustPeakFrac = Tuning(wind, "MaxGustPeakFrac"),
                fixedStep = Time.fixedDeltaTime
            };
            return JsonConvert.SerializeObject(new {
                v = 1, elapsed, isScripted, scripted, regions, airports, grid, strikes, turbulence,
                gustPeakMps = wind == null ? null : Number(wind.DebugGustPeak),
                gustRmsMps = wind == null ? null : Number(wind.DebugGustRMS)
            });
        }
    }
}
