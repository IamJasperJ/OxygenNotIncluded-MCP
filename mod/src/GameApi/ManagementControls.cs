using System;
using System.Collections.Generic;
using System.Linq;
using Newtonsoft.Json.Linq;
using OniAiBridge.Net;
using UnityEngine;

namespace OniAiBridge.GameApi
{
    public sealed partial class OniGameApi
    {
        private static bool IsCompatibleSeed(PlantablePlot plot, GameObject seedPrefab, PlantableSeed seed)
        {
            if (plot == null || seedPrefab == null || seed == null) return false;
            if (seed.Direction != plot.Direction) return false;
            var kprefab = seedPrefab.GetComponent<KPrefabID>();
            if (kprefab == null) return false;
            var possible = plot.possibleDepositObjectTags;
            if (possible != null && possible.Count > 0 && !possible.Any(t => kprefab.HasTag(t)))
                return false;
            return plot.IsValidEntity(seedPrefab);
        }

        private static List<PlantableSeed> CompatibleSeeds(PlantablePlot plot, WorldContainer world)
        {
            var result = new List<PlantableSeed>();
            if (DiscoveredResources.Instance == null) return result;
            var discovered = DiscoveredResources.Instance.GetDiscovered();
            if (discovered == null) return result;
            foreach (var tag in discovered)
            {
                var prefab = Assets.TryGetPrefab(tag);
                var seed = prefab == null ? null : prefab.GetComponent<PlantableSeed>();
                if (seed != null && IsCompatibleSeed(plot, prefab, seed))
                {
                    result.Add(seed);
                }
            }
            return result;
        }

        private static JToken PlantableInfo(BuildingComplete building)
        {
            var plot = building.GetComponent<PlantablePlot>();
            if (plot == null) return JValue.CreateNull();
            var worldId = WorldOf(building.GetCell());
            var world = worldId.HasValue ? WorldFor(worldId.Value) : ClusterManager.Instance.activeWorld;
            var inventory = world == null ? null : world.worldInventory;
            bool invReady = inventory != null && inventory.HasValidCount;
            var seeds = new JArray();
            foreach (var seed in CompatibleSeeds(plot, world)
                .OrderBy(s => EntityPrefab(s), StringComparer.Ordinal))
            {
                string seedId = EntityPrefab(seed);
                var seedTag = new Tag(seedId);
                seeds.Add(new JObject {
                    ["id"] = seedId,
                    ["name"] = MaterialName(seedTag),
                    ["plant_id"] = seed.PlantID.Name,
                    ["available_units"] = invReady ? new JValue(inventory.GetAmount(seedTag, false)) : JValue.CreateNull()
                });
            }
            var occupant = plot.Occupant;
            var harvest = occupant == null ? null : occupant.GetComponent<HarvestDesignatable>();
            var reqTag = plot.requestedEntityTag;
            return new JObject {
                ["occupant_id"] = occupant == null ? JValue.CreateNull() : (JToken)EntityPrefab(occupant.transform),
                ["auto_harvest"] = harvest == null ? JValue.CreateNull() : new JValue(harvest.HarvestWhenReady),
                ["requested_seed_id"] = reqTag.IsValid && !string.IsNullOrEmpty(reqTag.Name)
                    ? (JToken)reqTag.Name : JValue.CreateNull(),
                ["available_seeds"] = seeds
            };
        }

        public JObject SetPlanting(int id, string seedId, bool? autoHarvest)
        {
            var building = BuildingFor(id);
            var plot = building.GetComponent<PlantablePlot>();
            if (plot == null) throw Unavailable("not_plantable");
            if (seedId == null)
            {
                plot.CancelActiveRequest();
                if (plot.Occupant != null) plot.OrderRemoveOccupant();
            }
            else
            {
                var prefab = Assets.TryGetPrefab(new Tag(seedId));
                var seed = prefab == null ? null : prefab.GetComponent<PlantableSeed>();
                if (seed == null || !IsCompatibleSeed(plot, prefab, seed))
                    throw UnknownEntity("seed_id", new JValue(seedId));
                if (plot.Occupant != null && EntityPrefab(plot.Occupant.transform) != seed.PlantID.Name)
                {
                    plot.OrderRemoveOccupant();
                }
                if (plot.Occupant == null || EntityPrefab(plot.Occupant.transform) != seed.PlantID.Name)
                {
                    plot.CreateOrder(new Tag(seedId), Tag.Invalid);
                }
            }
            var occupant = plot.Occupant;
            var harvest = occupant == null ? null : occupant.GetComponent<HarvestDesignatable>();
            if (autoHarvest.HasValue && harvest != null)
            {
                harvest.SetHarvestWhenReady(autoHarvest.Value);
            }
            var reqTag = plot.requestedEntityTag;
            return new JObject {
                ["instance_id"] = id,
                ["occupant_id"] = occupant == null ? JValue.CreateNull() : (JToken)EntityPrefab(occupant.transform),
                ["requested_seed_id"] = reqTag.IsValid && !string.IsNullOrEmpty(reqTag.Name)
                    ? (JToken)reqTag.Name : JValue.CreateNull(),
                ["auto_harvest"] = harvest == null ? JValue.CreateNull() : new JValue(harvest.HarvestWhenReady)
            };
        }

        private static JToken ControlsInfo(BuildingComplete building)
        {
            var go = building.gameObject;
            var range = go.GetInterfaceComponentOrSMI<IActivationRangeTarget>();
            var threshold = go.GetInterfaceComponentOrSMI<IThresholdSwitch>();
            var capacity = go.GetInterfaceComponentOrSMI<IUserControlledCapacity>();
            var valve = building.GetComponent<Valve>();
            var logicSwitch = building.GetComponent<LogicSwitch>();
            var slider = go.GetInterfaceComponentOrSMI<ISingleSliderControl>();
            var obj = new JObject();
            if (range != null)
            {
                obj["activation_range"] = new JObject {
                    ["activate"] = range.ActivateValue,
                    ["deactivate"] = range.DeactivateValue,
                    ["min"] = range.MinValue,
                    ["max"] = range.MaxValue,
                    ["whole_numbers"] = range.UseWholeNumbers
                };
            }
            if (threshold != null)
            {
                obj["threshold"] = new JObject {
                    ["threshold"] = threshold.Threshold,
                    ["activate_above"] = threshold.ActivateAboveThreshold,
                    ["current_value"] = threshold.CurrentValue,
                    ["min"] = threshold.RangeMin,
                    ["max"] = threshold.RangeMax,
                    ["units"] = GameText.Clean(threshold.ThresholdValueUnits())
                };
            }
            if (capacity != null && capacity.ControlEnabled())
            {
                obj["capacity"] = new JObject {
                    ["max_capacity"] = capacity.UserMaxCapacity,
                    ["stored"] = capacity.AmountStored,
                    ["min"] = capacity.MinCapacity,
                    ["max"] = capacity.MaxCapacity,
                    ["units"] = GameText.Clean(capacity.CapacityUnits),
                    ["whole_values"] = capacity.WholeValues
                };
            }
            if (valve != null)
            {
                obj["valve"] = new JObject {
                    ["desired_flow_kg_s"] = valve.DesiredFlow,
                    ["max_flow_kg_s"] = valve.MaxFlow
                };
            }
            if (logicSwitch != null)
            {
                obj["switch_on"] = logicSwitch.IsSwitchedOn;
            }
            if (slider != null && ReferenceEquals(slider, range) == false && ReferenceEquals(slider, threshold) == false
                && ReferenceEquals(slider, capacity) == false && valve == null)
            {
                obj["slider"] = new JObject {
                    ["value"] = slider.GetSliderValue(0),
                    ["min"] = slider.GetSliderMin(0),
                    ["max"] = slider.GetSliderMax(0),
                    ["units"] = GameText.Clean(slider.SliderUnits ?? "")
                };
            }
            return obj.Count == 0 ? JValue.CreateNull() : (JToken)obj;
        }

        private static float FloatField(JObject p, string field, float min, float max)
        {
            var token = p[field];
            if (token == null || (token.Type != JTokenType.Integer && token.Type != JTokenType.Float))
                throw Protocol.Invalid(field);
            double value = (double)token;
            if (double.IsNaN(value) || double.IsInfinity(value) || value < min - 1e-4 || value > max + 1e-4)
                throw Protocol.Invalid(field);
            return (float)Math.Max(min, Math.Min(max, value));
        }

        public JObject SetBuildingControl(int id, string kind, JObject p)
        {
            var building = BuildingFor(id);
            var go = building.gameObject;
            if (kind == "activation_range")
            {
                var range = go.GetInterfaceComponentOrSMI<IActivationRangeTarget>();
                if (range == null) throw Unavailable("control_unavailable");
                if (p["activate"] == null && p["deactivate"] == null) throw Protocol.Invalid("activate");
                if (p["activate"] != null)
                    range.ActivateValue = FloatField(p, "activate", range.MinValue, range.MaxValue);
                if (p["deactivate"] != null)
                    range.DeactivateValue = FloatField(p, "deactivate", range.MinValue, range.MaxValue);
            }
            else if (kind == "threshold")
            {
                var threshold = go.GetInterfaceComponentOrSMI<IThresholdSwitch>();
                if (threshold == null) throw Unavailable("control_unavailable");
                if (p["threshold"] == null && p["activate_above"] == null) throw Protocol.Invalid("threshold");
                if (p["threshold"] != null)
                    threshold.Threshold = FloatField(p, "threshold", threshold.RangeMin, threshold.RangeMax);
                if (p["activate_above"] != null)
                {
                    if (p["activate_above"].Type != JTokenType.Boolean) throw Protocol.Invalid("activate_above");
                    threshold.ActivateAboveThreshold = (bool)p["activate_above"];
                }
            }
            else if (kind == "capacity")
            {
                var capacity = go.GetInterfaceComponentOrSMI<IUserControlledCapacity>();
                if (capacity == null || !capacity.ControlEnabled()) throw Unavailable("control_unavailable");
                capacity.UserMaxCapacity = FloatField(p, "max_capacity", capacity.MinCapacity, capacity.MaxCapacity);
            }
            else if (kind == "valve")
            {
                var valve = building.GetComponent<Valve>();
                if (valve == null) throw Unavailable("control_unavailable");
                valve.ChangeFlow(FloatField(p, "flow_kg_s", 0f, valve.MaxFlow));
            }
            else if (kind == "switch")
            {
                var logicSwitch = building.GetComponent<LogicSwitch>();
                if (logicSwitch == null) throw Unavailable("control_unavailable");
                if (p["on"] == null || p["on"].Type != JTokenType.Boolean) throw Protocol.Invalid("on");
                bool target = (bool)p["on"];
                if (logicSwitch.IsSwitchedOn != target) logicSwitch.ToggledByPlayer();
            }
            else if (kind == "slider")
            {
                var slider = go.GetInterfaceComponentOrSMI<ISingleSliderControl>();
                if (slider == null) throw Unavailable("control_unavailable");
                float val = FloatField(p, "value", slider.GetSliderMin(0), slider.GetSliderMax(0));
                slider.SetSliderValue(val, 0);
            }
            return new JObject {
                ["instance_id"] = id,
                ["kind"] = kind,
                ["controls"] = ControlsInfo(building)
            };
        }

        public JObject CameraFocus(int x, int y, double? zoom)
        {
            var camera = CameraController.Instance;
            if (camera == null) throw Unavailable("camera_unavailable");
            int cell = Grid.XYToCell(x, y);
            int? targetWorldId = WorldOf(cell);
            if (!targetWorldId.HasValue) throw Unavailable("camera_unavailable");
            var world = WorldFor(targetWorldId.Value);
            if (ClusterManager.Instance.activeWorldId != world.id)
            {
                ClusterManager.Instance.SetActiveWorld(world.id);
            }
            float ortho = zoom.HasValue ? (float)zoom.Value : camera.targetOrthographicSize;
            if (ortho <= 0f) ortho = 10f;
            var pos = Grid.CellToPosCCC(cell, Grid.SceneLayer.Move);
            camera.ClearFollowTarget();
            camera.SetTargetPos(pos, ortho, playSound: false);
            return new JObject {
                ["x"] = x,
                ["y"] = y,
                ["world_id"] = ClusterManager.Instance.activeWorldId,
                ["orthographic_size"] = ortho
            };
        }
    }
}
