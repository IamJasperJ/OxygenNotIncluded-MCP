using System;
using System.Collections.Generic;
using System.Linq;
using Newtonsoft.Json.Linq;

namespace OniAiBridge.GameApi
{
    public sealed partial class OniGameApi
    {
        public JObject Rooms(int? worldId, PageRequest page)
        {
            var world = WorldFor(worldId);
            var items = new List<JObject>();
            var prober = Game.Instance.roomProber;
            if (prober != null)
            {
                foreach (var room in prober.rooms)
                {
                    if (room == null || room.cavity == null || room.roomType == null) continue;
                    var visibleCells = room.cavity.cells.Where(cell => VisibleCell(cell, world.id)).ToList();
                    var visible = visibleCells.Select(Position).ToList();
                    if (visible.Count == 0) continue;
                    int x = visible.Min(c => c.X), y = visible.Min(c => c.Y);
                    var buildings = room.buildings.Where(b => b != null && VisibleBuilding(b.GetComponent<BuildingComplete>(), world.id))
                        .Select(b => b.InstanceID).Distinct().OrderBy(id => id);
                    items.Add(new JObject {
                        ["room_type"] = room.roomType.Id, ["name"] = GameText.Clean(room.GetProperName()),
                        ["x"] = x, ["y"] = y, ["w"] = visible.Max(c => c.X) - x + 1,
                        ["h"] = visible.Max(c => c.Y) - y + 1, ["explored_cells"] = visible.Count,
                        ["partial"] = visible.Count < room.cavity.NumCells, ["building_ids"] = new JArray(buildings),
                        ["environment"] = RoomEnvironment(visibleCells)
                    });
                }
            }
            var result = PageItems(items.OrderBy(r => (int)r["y"]).ThenBy(r => (int)r["x"])
                .ThenBy(r => (string)r["room_type"], StringComparer.Ordinal).ToList(), page);
            result["world_id"] = world.id;
            return result;
        }

        private static JObject RoomEnvironment(IList<int> cells)
        {
            var open = cells.Where(cell => !Grid.Element[cell].IsSolid).ToList();
            int breathable = open.Count(cell => IsBreathable(Grid.Element[cell].id) && Grid.Mass[cell] >= 0.05f);
            return new JObject {
                ["breathable_pct"] = open.Count == 0 ? JValue.CreateNull() : new JValue(100.0 * breathable / open.Count),
                ["avg_temperature_c"] = open.Count == 0 ? JValue.CreateNull() :
                    new JValue(open.Average(cell => (double)Grid.Temperature[cell] - 273.15)),
                ["liquid_cells"] = open.Count(cell => Grid.Element[cell].IsLiquid),
                ["gas_mass_kg"] = open.Where(cell => Grid.Element[cell].IsGas).Sum(cell => (double)Grid.Mass[cell])
            };
        }

        private static JObject WireState(Wire wire)
        {
            return new JObject { ["network_id"] = wire.NetworkID, ["connected"] = wire.IsConnected,
                ["rated_w"] = Wire.GetMaxWattageAsFloat(wire.GetMaxWattageRating()),
                ["connections"] = (int)wire.GetWireConnections() };
        }

        private static JObject GeneratorState(Generator generator)
        {
            // RUNTIME: WattageRating/Capacity/JoulesAvailable represent W/J (compare generator UI).
            return new JObject { ["circuit_id"] = generator.CircuitID, ["rated_w"] = generator.WattageRating,
                ["stored_j"] = generator.JoulesAvailable, ["capacity_j"] = generator.Capacity };
        }

        public JObject Power(int? worldId, PageRequest page)
        {
            var world = WorldFor(worldId);
            var items = new List<JObject>();
            foreach (var building in Components.BuildingCompletes.Items.Where(b => VisibleBuilding(b, world.id))
                .OrderBy(b => EntityId(b).Value))
            {
                var wire = building.GetComponent<Wire>();
                var generator = building.GetComponent<Generator>();
                if (wire == null && generator == null) continue;
                var pos = Position(building.GetCell());
                items.Add(new JObject {
                    ["instance_id"] = EntityId(building).Value, ["id"] = building.Def.PrefabID,
                    ["x"] = pos.X, ["y"] = pos.Y,
                    ["wire"] = wire == null ? JValue.CreateNull() : (JToken)WireState(wire),
                    ["generator"] = generator == null ? JValue.CreateNull() : (JToken)GeneratorState(generator)
                });
            }
            var result = PageItems(items, page);
            result["world_id"] = world.id;
            return result;
        }

        public JObject PowerCircuits(int? worldId)
        {
            var world = WorldFor(worldId);
            var cm = Game.Instance == null ? null : Game.Instance.circuitManager;
            var circuits = new JArray();
            if (cm != null)
            {
                var wireCounts = new SortedDictionary<ushort, int>();
                foreach (var building in Components.BuildingCompletes.Items.Where(b => VisibleBuilding(b, world.id)))
                {
                    var wire = building.GetComponent<Wire>();
                    var gen = building.GetComponent<Generator>();
                    if (wire == null && gen == null) continue;
                    ushort cid = cm.GetCircuitID(building.GetCell());
                    if (cid == CircuitManager.INVALID_ID && gen != null) cid = gen.CircuitID;
                    if (cid == CircuitManager.INVALID_ID) continue;
                    int count;
                    wireCounts.TryGetValue(cid, out count);
                    wireCounts[cid] = count + (wire != null ? 1 : 0);
                }
                foreach (var pair in wireCounts)
                {
                    ushort cid = pair.Key;
                    float used = cm.GetWattsUsedByCircuit(cid);
                    float needed = cm.GetWattsNeededWhenActive(cid);
                    float generated = cm.GetWattsGeneratedByCircuit(cid);
                    float potential = cm.GetPotentialWattsGeneratedByCircuit(cid);
                    float maxSafe = cm.GetMaxSafeWattageForCircuit(cid);
                    bool hasBatt = cm.HasBatteries(cid);
                    var gens = cm.GetGeneratorsOnCircuit(cid);
                    var consumers = cm.GetConsumersOnCircuit(cid);
                    var batteries = cm.GetBatteriesOnCircuit(cid);
                    circuits.Add(new JObject {
                        ["circuit_id"] = (int)cid,
                        ["watts_used"] = used < 0f ? JValue.CreateNull() : new JValue(used),
                        ["watts_needed_when_active"] = needed,
                        ["watts_generated"] = generated,
                        ["potential_watts_generated"] = potential,
                        ["max_safe_w"] = maxSafe,
                        ["overloaded"] = used >= 0f && maxSafe > 0f && used > maxSafe,
                        ["joules_available"] = cm.GetJoulesAvailableOnCircuit(cid),
                        ["battery_min_pct"] = hasBatt ? new JValue(cm.GetMinBatteryPercentFullOnCircuit(cid) * 100.0) : JValue.CreateNull(),
                        ["wire_count"] = pair.Value,
                        ["generator_count"] = gens == null ? 0 : gens.Count,
                        ["consumer_count"] = consumers == null ? 0 : consumers.Count,
                        ["battery_count"] = batteries == null ? 0 : batteries.Count
                    });
                }
            }
            return new JObject { ["world_id"] = world.id, ["circuits"] = circuits };
        }

        private static JToken FluidContents(Conduit conduit, int cell)
        {
            var flow = conduit.GetFlowManager();
            if (flow == null) return JValue.CreateNull();
            var contents = flow.GetContents(cell);
            if (contents.mass <= 0f || contents.element == SimHashes.Vacuum) return JValue.CreateNull();
            return new JObject {
                ["element"] = contents.element.ToString(),
                ["mass_kg"] = contents.mass,
                ["temperature_c"] = contents.temperature - 273.15,
                ["disease_id"] = DiseaseId(contents.diseaseIdx, contents.diseaseCount),
                ["disease_count"] = contents.diseaseCount
            };
        }

        private static JToken SolidContents(int cell)
        {
            var flow = SolidConduit.GetFlowManager();
            if (flow == null) return JValue.CreateNull();
            var contents = flow.GetContents(cell);
            var pickupable = flow.GetPickupable(contents.pickupableHandle);
            if (pickupable == null) return JValue.CreateNull();
            var primary = pickupable.GetComponent<PrimaryElement>();
            return new JObject {
                ["id"] = EntityPrefab(pickupable),
                ["mass_kg"] = primary == null ? 0.0 : (double)primary.Mass,
                ["temperature_c"] = primary == null ? JValue.CreateNull() : new JValue(primary.Temperature - 273.15)
            };
        }

        private static JToken LogicSignal(int cell)
        {
            var mgr = Game.Instance == null ? null : Game.Instance.logicCircuitManager;
            var net = mgr == null ? null : mgr.GetNetworkForCell(cell);
            return net == null ? JValue.CreateNull() : new JValue(net.OutputValue);
        }

        private static JObject UtilityRow(BuildingComplete building, string kind, bool connected, JToken connections)
        {
            return new JObject { ["instance_id"] = EntityId(building).Value, ["id"] = building.Def.PrefabID,
                ["kind"] = kind, ["connected"] = connected, ["connections"] = connections };
        }

        public JObject Utilities(IList<GridPoint> cells)
        {
            var items = new JArray();
            foreach (var point in cells)
            {
                int cell = Grid.XYToCell(point.X, point.Y);
                var row = new JObject { ["x"] = point.X, ["y"] = point.Y, ["explored"] = IsExplored(cell) };
                if (IsExplored(cell))
                {
                    var utilities = new JArray();
                    foreach (var building in CompletedAt(cell, true, allLayers: true)
                        .Where(b => EntityId(b).HasValue).OrderBy(b => EntityId(b).Value))
                    {
                        var wire = building.GetComponent<Wire>();
                        var logic = building.GetComponent<LogicWire>();
                        var conduit = building.GetComponent<Conduit>();
                        var solid = building.GetComponent<SolidConduit>();
                        if (wire != null) utilities.Add(UtilityRow(building, "wire", wire.IsConnected, new JValue((int)wire.GetWireConnections())));
                        if (logic != null)
                        {
                            var entry = UtilityRow(building, "logic", logic.IsConnected, new JValue((int)logic.GetWireConnections()));
                            entry["signal"] = LogicSignal(cell);
                            utilities.Add(entry);
                        }
                        if (conduit != null)
                        {
                            string kind = conduit.ConduitType.ToString().ToLowerInvariant();
                            if (kind != "gas" && kind != "liquid") continue;
                            var manager = conduit.GetNetworkManager();
                            // RUNTIME: display connections at the queried cell correspond to the conduit overlay.
                            var entry = UtilityRow(building, kind, !conduit.IsDisconnected(),
                                manager == null ? JValue.CreateNull() : new JValue((int)manager.GetDisplayConnections(cell)));
                            entry["contents"] = FluidContents(conduit, cell);
                            utilities.Add(entry);
                        }
                        if (solid != null)
                        {
                            var manager = solid.GetNetworkManager();
                            var entry = UtilityRow(building, "solid", solid.GetNetwork() != null,
                                manager == null ? JValue.CreateNull() : new JValue((int)manager.GetDisplayConnections(cell)));
                            entry["contents"] = SolidContents(cell);
                            utilities.Add(entry);
                        }
                    }
                    row["utilities"] = utilities;
                }
                items.Add(row);
            }
            return new JObject { ["cells"] = items, ["count"] = cells.Count };
        }
    }
}
