using System;
using System.Collections.Generic;
using Newtonsoft.Json;
using UnityEngine;

namespace Bleakrock
{
    // Called only on Unity's main thread. Do not serialize any Unity objects.
    internal static class Instruments
    {
        private static Aircraft lastPlane;
        private static ASI airspeed;
        private static int ground;
        private static float nextEquipment;
        private static Dictionary<string, object> equipment;

        // Match the five upgrade slots surveyed by game/aircraft.py. Never
        // substitute stock equipment while the plane is still being restored.
        private static Dictionary<string, object> Equipment(Aircraft plane)
        {
            var options = new Dictionary<string, object>();
            var slots = plane.GetUpgradeSlots();
            if (slots == null) return null;
            foreach (UpgradeSlot slot in slots)
            {
                if (slot == null) continue;
                var item = slot.GetAttachedItem();
                switch (slot.name)
                {
                    case "PropellerSlot":
                        if (item != null && item.name.StartsWith("Propeller", StringComparison.Ordinal))
                            options["prop"] = item.name.Substring("Propeller".Length);
                        break;
                    case "MainWheelsSlot":
                        if (item != null && item.name.StartsWith("MainWheels", StringComparison.Ordinal))
                            options["wheels"] = item.name.Substring("MainWheels".Length);
                        break;
                    case "SlatsSlot": options["Slats"] = item != null; break;
                    case "WingDroopSlot": options["WingDroops"] = item != null; break;
                    case "VGSlot": options["VortexGenerators"] = item != null; break;
                }
            }
            return options.Count == 5 ? options : null;
        }

        private static float Usable(FuelTank tank)
        {
            return Mathf.Clamp(tank.GetCurrentFuelLitres() - tank.GetMinUsableFuelLevel(), 0, tank.maxUsableLitres);
        }

        private static void Number(Dictionary<string, object> data, string key, float value)
        {
            if (!float.IsNaN(value) && !float.IsInfinity(value)) data[key] = Math.Round(value, 3);
        }

        public static string AircraftData(Aircraft plane)
        {
            if (lastPlane != plane)
            {
                lastPlane = plane;
                ground = LayerMask.GetMask("Ground");
                airspeed = null;
                nextEquipment = 0;
            }
            if (Time.realtimeSinceStartup >= nextEquipment)
            {
                if (airspeed == null) airspeed = plane.GetComponentInChildren<ASI>(true);
                equipment = Equipment(plane);
                nextEquipment = Time.realtimeSinceStartup + 1;
            }
            var data = new Dictionary<string, object>();
            if (equipment != null) data["equipment"] = equipment;
            var balance = plane.GetWeightAndBalance();
            // This is the cargo screen's pounds scale, including installed items.
            if (balance != null && balance.Mass > 0) Number(data, "weightLb", balance.Mass);
            float clock = GameTime.timeScale > 0 ? GameTime.timeScale : GameTime.normalTimeScale;
            data["gameDays"] = (double)GameTime.ElapsedTime;
            data["clock"] = clock;
            Transform t = plane.transform;
            // The cockpit ASI stores mph, retaining needle freeze and pitot blockage.
            if (airspeed != null && airspeed.Pitot != null)
                Number(data, "iasMps", airspeed.IndicatedAirspeed / Conversions.MetersPerSecondToMilesPerHour);
            Number(data, "tasMps", Mathf.Max(0, -Vector3.Dot(plane.GetRelativeWind(), t.forward)));
            RaycastHit hit;
            if (ground != 0 && Physics.Raycast(t.position, Vector3.down, out hit, Mathf.Infinity, ground, QueryTriggerInteraction.Ignore))
            {
                var ocean = World.GetOcean();
                float distance = ocean == null ? hit.distance : Mathf.Min(hit.distance, t.position.y - ocean.transform.position.y);
                Number(data, "aglM", Mathf.Max(0, distance));
            }
            var weather = WeatherController.Get();
            if (weather != null)
            {
                if (weather.GetCurrentPlayerRegion() != null) Number(data, "oatC", weather.GetCurrentTemperature());
                if (weather.wind != null)
                {
                    Vector3 wind = weather.wind.finalAircraftWind;
                    Number(data, "windEastMps", wind.x);
                    Number(data, "windNorthMps", wind.z);
                }
            }
            var engine = plane.GetEngine(0);
            if (engine != null)
            {
                if (engine.PortFuelTank != null && engine.StarboardFuelTank != null)
                {
                    Number(data, "fuelL", Usable(engine.PortFuelTank) + Usable(engine.StarboardFuelTank));
                }
                var p = engine.engineParameters;
                if (p != null)
                {
                    Number(data, "rpm", p.rpm);
                    // FuelDrawRateScaled is litres drawn per physical second.
                    // EngineTestbed stops updating the cached value at shutdown.
                    if (clock > 0) Number(data, "flowLph", p.EngineRunning ? p.FuelDrawRateScaled * 3600f / clock : 0);
                }
            }
            return JsonConvert.SerializeObject(data);
        }

        public static string Airports()
        {
            var world = World.GetWorld();
            var fields = world == null ? null : world.GetAirportsInWorld();
            if (fields == null) return "{}";
            var result = new Dictionary<string, object>();
            foreach (Airport field in fields)
            {
                if (field == null || field.AirportType == Airport.Type.Isolated || field.UpgradableFacilities == null) continue;
                var services = new List<string>();
                foreach (var facility in field.UpgradableFacilities)
                {
                    if (facility == null || !facility.Unlocked) continue;
                    switch (facility.UpgradeType)
                    {
                        case AirportUpgradeTypes.FUEL_PUMP: services.Add("fuel"); break;
                        case AirportUpgradeTypes.MAINTENANCE: services.Add("maintenance"); break;
                        case AirportUpgradeTypes.HANGAR: services.Add("hangar"); break;
                        case AirportUpgradeTypes.CELL_TOWER: services.Add("cell"); break;
                        case AirportUpgradeTypes.MEDICAL_CENTER: services.Add("medical"); break;
                    }
                }
                double? price = null;
                if (services.Contains("fuel"))
                {
                    var pumps = field.GetFuelPumps();
                    var lockdown = field.GetLockdown();
                    bool restricted = lockdown != null && lockdown.enabled;
                    if (pumps != null && (!restricted || GlobalConstantsData.Instance != null))
                    {
                        double multiplier = restricted ? GlobalConstantsData.Instance.Economy.LockdownImpact : 1;
                        foreach (var pump in pumps)
                            if (pump != null && (!price.HasValue || pump.CostPerLitre * multiplier < price.Value))
                                price = pump.CostPerLitre * multiplier;
                    }
                }
                result[field.name] = new { discovered = field.Discovered, fuel = price, landing = field.GetLandingFee(), services };
            }
            return JsonConvert.SerializeObject(result);
        }
    }
}
