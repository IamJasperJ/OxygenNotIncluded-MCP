using System;
using System.Collections.Generic;
using System.Linq;
using HarmonyLib;
using Newtonsoft.Json.Linq;
using OniAiBridge.Net;
using UnityEngine;

namespace OniAiBridge.GameApi
{
    public sealed partial class OniGameApi
    {
        private static readonly HashSet<BuildingUnderConstruction> Plans = new HashSet<BuildingUnderConstruction>();

        // RUNTIME: save load and manual placement both call OnSpawn, and cancel/finish call OnCleanUp.
        // Check an existing plan after loading, then finish and cancel separate plans.
        [HarmonyPatch(typeof(BuildingUnderConstruction), "OnSpawn")]
        private static class TrackPlanSpawn
        {
            private static void Postfix(BuildingUnderConstruction __instance)
            {
                Plans.Add(__instance);
            }
        }

        [HarmonyPatch(typeof(BuildingUnderConstruction), "OnCleanUp")]
        private static class TrackPlanCleanup
        {
            private static void Prefix(BuildingUnderConstruction __instance)
            {
                Plans.Remove(__instance);
            }
        }

        private static bool IsUtilityLayer(ObjectLayer layer)
        {
            switch (layer)
            {
                case ObjectLayer.GasConduit: case ObjectLayer.GasConduitTile: case ObjectLayer.GasConduitConnection:
                case ObjectLayer.LiquidConduit: case ObjectLayer.LiquidConduitTile: case ObjectLayer.LiquidConduitConnection:
                case ObjectLayer.SolidConduit: case ObjectLayer.SolidConduitTile: case ObjectLayer.SolidConduitConnection:
                case ObjectLayer.Wire: case ObjectLayer.WireTile: case ObjectLayer.WireConnectors:
                case ObjectLayer.LogicWire: case ObjectLayer.LogicWireTile:
                case ObjectLayer.TravelTube: case ObjectLayer.TravelTubeTile: case ObjectLayer.TravelTubeConnection:
                    return true;
                default:
                    return false;
            }
        }

        private static bool IsStructureLayer(ObjectLayer layer)
        {
            return Array.IndexOf(StructureLayers, layer) >= 0;
        }

        private static bool AllowsOrientation(PermittedRotations allowed, Orientation orientation)
        {
            // RUNTIME: R90 toggles between neutral and 90 degrees. Compare against the game's rotation tool.
            return orientation == Orientation.Neutral
                || (allowed == PermittedRotations.R90 && orientation == Orientation.R90)
                || (allowed == PermittedRotations.R360 && orientation >= Orientation.R90 && orientation <= Orientation.R270)
                || (allowed == PermittedRotations.FlipH && orientation == Orientation.FlipH)
                || (allowed == PermittedRotations.FlipV && orientation == Orientation.FlipV);
        }

        private static JObject Footprint(int x, int y, int width, int height)
        {
            return new JObject { ["x"] = x, ["y"] = y, ["w"] = width, ["h"] = height };
        }

        private sealed class SkippedCells
        {
            private int total;
            private readonly JObject reasons = new JObject();
            private readonly JArray cells = new JArray();

            public void Add(GridPoint point, string reason, string detail = null)
            {
                total++;
                reasons[reason] = ((int?)reasons[reason] ?? 0) + 1;
                if (cells.Count < 50)
                {
                    var item = new JObject { ["x"] = point.X, ["y"] = point.Y, ["reason"] = reason };
                    if (detail != null)
                    {
                        item["detail"] = GameText.Clean(detail);
                    }
                    cells.Add(item);
                }
            }

            public JObject Result(string key, int affected)
            {
                return new JObject
                {
                    [key] = affected, ["skipped_total"] = total, ["reasons"] = reasons, ["skipped"] = cells
                };
            }
        }

        public JObject Build(string id, string orientationName, IList<string> materials, int priority, bool dryRun,
            bool batch, Func<IList<GridPoint>> resolveCells)
        {
            var def = LookupBuilding(id);
            var orientation = (Orientation)Enum.Parse(typeof(Orientation), orientationName);
            var world = ClusterManager.Instance.activeWorld;
            List<Tag>[] slots = null;
            if (def != null)
            {
                if (batch && (def.WidthInCells != 1 || def.HeightInCells != 1))
                {
                    throw Protocol.Invalid("area");
                }
                if (!AllowsOrientation(def.PermittedRotations, orientation))
                {
                    throw Protocol.Invalid("orientation");
                }
                if (materials != null)
                {
                    slots = MaterialOptions(def, world);
                    if (materials.Count != slots.Length || materials.Where((name, i) =>
                        !slots[i].Any(tag => tag.Name == name)).Any())
                    {
                        throw Protocol.Invalid("materials");
                    }
                }
            }

            var points = resolveCells();
            if (def == null)
            {
                throw UnknownBuilding(id);
            }
            // RUNTIME: rotated PlacementOffsets use the same anchor as TryPlace. Check even-width and
            // asymmetric buildings at every supported rotation, including next to a world edge.
            var offsets = def.PlacementOffsets.Select(offset => Rotatable.GetRotatedCellOffset(offset, orientation)).ToArray();
            int left = offsets.Min(offset => offset.x);
            int bottom = offsets.Min(offset => offset.y);
            int width = offsets.Max(offset => offset.x) - left + 1;
            int height = offsets.Max(offset => offset.y) - bottom + 1;
            foreach (var point in points)
            {
                if (point.X + (long)width > Width || point.Y + (long)height > Height)
                {
                    throw new RpcException(-32001, "坐标或区域越界");
                }
            }
            if (IsUtilityLayer(def.ObjectLayer))
            {
                throw new RpcException(-32005, "暂不支持管线类建筑");
            }
            if (!IsAvailable(def))
            {
                throw new RpcException(-32006, "建筑尚未解锁");
            }

            slots = slots ?? MaterialOptions(def, world);
            if (materials == null && slots.Any(options => options.Count == 0))
            {
                throw Protocol.Invalid("materials");
            }
            var selected = slots.Select((options, i) => materials == null ? options[0]
                : options.First(tag => tag.Name == materials[i])).ToList();
            var skipped = new SkippedCells();
            int placed = 0;
            GameObject preview = def.BuildingPreview == null ? null : UnityEngine.Object.Instantiate(def.BuildingPreview);
            var previewRotatable = preview == null ? null : preview.GetComponent<Rotatable>();
            try
            {
                if (previewRotatable != null)
                {
                    previewRotatable.SetOrientation(orientation);
                }
                foreach (var point in points)
                {
                    bool explored = true;
                    for (int dy = 0; explored && dy < height; dy++)
                    {
                        for (int dx = 0; explored && dx < width; dx++)
                        {
                            explored = IsExplored(Grid.XYToCell(point.X + dx, point.Y + dy));
                        }
                    }
                    if (!explored)
                    {
                        skipped.Add(point, "unexplored");
                        continue;
                    }
                    int anchor = Grid.XYToCell(point.X - left, point.Y - bottom);
                    var pos = Grid.CellToPosCBC(anchor, def.SceneLayer);
                    if (preview != null)
                    {
                        preview.transform.position = pos;
                    }
                    var sourceGo = preview ?? def.BuildingPreview;
                    string reason;
                    // RUNTIME: use a positioned temporary preview clone without calling LogicPorts.OnMove()
                    // (which registers physical ports); AreLogicPortsInValidPositions calls HackRefreshVisualizers(),
                    // so we remove its temporary visual elements from logicCircuitManager immediately afterward.
                    bool valid = def.IsValidPlaceLocation(sourceGo, anchor, orientation, false, out reason, true);
                    RemovePreviewLogicPorts(preview);
                    if (!valid)
                    {
                        skipped.Add(point, "invalid_location", reason ?? "");
                        continue;
                    }
                    if (!dryRun)
                    {
                        var plan = def.TryPlace(sourceGo, Grid.CellToPosCCC(anchor, def.SceneLayer), orientation, selected);
                        RemovePreviewLogicPorts(preview);
                        if (plan == null)
                        {
                            skipped.Add(point, "invalid_location", "游戏未能放置建造指令");
                            continue;
                        }
                        ApplyPriority(plan.transform, priority);
                        RememberPendingOrder(world, anchor);
                    }
                    placed++;
                }
            }
            finally
            {
                RemovePreviewLogicPorts(preview);
                if (preview != null)
                {
                    UnityEngine.Object.DestroyImmediate(preview);
                }
            }
            var result = skipped.Result("placed", placed);
            result["dry_run"] = dryRun;
            result["materials"] = new JArray(selected.Select(tag => tag.Name));
            if (!batch)
            {
                result["footprint"] = Footprint(points[0].X, points[0].Y, width, height);
            }
            return result;
        }

        public JObject PreviewMany(string id, string orientationName, IList<string> materials, Func<IList<GridPoint>> resolvePoints)
        {
            var def = LookupBuilding(id);
            var orientation = (Orientation)Enum.Parse(typeof(Orientation), orientationName);
            var world = ClusterManager.Instance.activeWorld;
            List<Tag>[] slots = null;
            if (def != null)
            {
                if (!AllowsOrientation(def.PermittedRotations, orientation))
                {
                    throw Protocol.Invalid("orientation");
                }
                if (materials != null)
                {
                    slots = MaterialOptions(def, world);
                    if (materials.Count != slots.Length || materials.Where((name, i) =>
                        !slots[i].Any(tag => tag.Name == name)).Any())
                    {
                        throw Protocol.Invalid("materials");
                    }
                }
            }
            var points = resolvePoints();
            if (def == null) throw UnknownBuilding(id);
            var offsets = def.PlacementOffsets.Select(offset => Rotatable.GetRotatedCellOffset(offset, orientation)).ToArray();
            int left = offsets.Min(offset => offset.x);
            int bottom = offsets.Min(offset => offset.y);
            int width = offsets.Max(offset => offset.x) - left + 1;
            int height = offsets.Max(offset => offset.y) - bottom + 1;
            foreach (var point in points)
            {
                if (point.X + (long)width > Width || point.Y + (long)height > Height)
                {
                    throw new RpcException(-32001, "坐标或区域越界");
                }
            }
            if (IsUtilityLayer(def.ObjectLayer)) throw new RpcException(-32005, "暂不支持管线类建筑");
            if (!IsAvailable(def)) throw new RpcException(-32006, "建筑尚未解锁");
            slots = slots ?? MaterialOptions(def, world);
            if (materials == null && slots.Any(options => options.Count == 0))
            {
                throw Protocol.Invalid("materials");
            }
            var selected = slots.Select((options, i) => materials == null ? options[0]
                : options.First(tag => tag.Name == materials[i])).ToList();
            var rows = new JArray();
            GameObject preview = def.BuildingPreview == null ? null : UnityEngine.Object.Instantiate(def.BuildingPreview);
            var previewRotatable = preview == null ? null : preview.GetComponent<Rotatable>();
            try
            {
                if (previewRotatable != null) previewRotatable.SetOrientation(orientation);
                foreach (var point in points)
                {
                    var row = new JObject {
                        ["x"] = point.X, ["y"] = point.Y,
                        ["footprint"] = Footprint(point.X, point.Y, width, height)
                    };
                    bool explored = true;
                    for (int dy = 0; explored && dy < height; dy++)
                    {
                        for (int dx = 0; explored && dx < width; dx++)
                        {
                            explored = IsExplored(Grid.XYToCell(point.X + dx, point.Y + dy));
                        }
                    }
                    if (!explored)
                    {
                        row["placed"] = 0;
                        row["reason"] = "unexplored";
                        rows.Add(row);
                        continue;
                    }
                    int anchor = Grid.XYToCell(point.X - left, point.Y - bottom);
                    if (preview != null) preview.transform.position = Grid.CellToPosCBC(anchor, def.SceneLayer);
                    string reason;
                    bool valid = def.IsValidPlaceLocation(preview ?? def.BuildingPreview, anchor, orientation, false, out reason, true);
                    RemovePreviewLogicPorts(preview);
                    row["placed"] = valid ? 1 : 0;
                    if (!valid)
                    {
                        row["reason"] = "invalid_location";
                        row["detail"] = GameText.Clean(reason ?? "");
                    }
                    rows.Add(row);
                }
            }
            finally
            {
                RemovePreviewLogicPorts(preview);
                if (preview != null) UnityEngine.Object.DestroyImmediate(preview);
            }
            return new JObject {
                ["building"] = id, ["orientation"] = orientationName,
                ["materials"] = new JArray(selected.Select(tag => tag.Name)),
                ["results"] = rows
            };
        }

        private static void RemovePreviewLogicPorts(GameObject preview)
        {
            var ports = preview == null ? null : preview.GetComponent<LogicPorts>();
            var manager = Game.Instance == null ? null : Game.Instance.logicCircuitManager;
            if (ports == null || manager == null) return;
            if (ports.inputPorts != null)
            {
                foreach (var elem in ports.inputPorts)
                {
                    if (elem != null) manager.RemoveVisElem(elem);
                }
            }
            if (ports.outputPorts != null)
            {
                foreach (var elem in ports.outputPorts)
                {
                    if (elem != null) manager.RemoveVisElem(elem);
                }
            }
        }

        private void RememberPendingOrder(WorldContainer world, int cell)
        {
            if (ordersBaseline && ordersWorld == world && ordersWorldId == world.id && Grid.WorldIdx[cell] == world.id)
            {
                lastOrdersCount = Math.Max(lastOrdersCount, 1);
            }
        }

        private static IEnumerable<BuildingComplete> CompletedAt(int cell, bool includeUtilities, bool allLayers = false)
        {
            var seen = new HashSet<BuildingComplete>();
            for (int layer = 0; layer < (int)ObjectLayer.NumLayers; layer++)
            {
                var objectLayer = (ObjectLayer)layer;
                if (!allLayers && !IsStructureLayer(objectLayer) && !(includeUtilities
                    && (IsUtilityLayer(objectLayer) || objectLayer == ObjectLayer.Backwall)))
                {
                    continue;
                }
                var obj = Grid.Objects[cell, layer];
                var building = obj == null ? null : obj.GetComponent<BuildingComplete>();
                if (building != null && seen.Add(building))
                {
                    yield return building;
                }
            }
        }

        private static IEnumerable<BuildingUnderConstruction> ActivePlans()
        {
            return Plans.Where(plan => plan != null && !plan.isNull && plan.PlacementCells != null
                && plan.GetComponent<Constructable>() != null);
        }

        private static IEnumerable<BuildingUnderConstruction> PlansIn(HashSet<int> cells)
        {
            return ActivePlans().Where(plan => plan.PlacementCells.Any(cells.Contains));
        }

        private static Deconstructable PendingRemoval(BuildingComplete building)
        {
            var removal = building.GetComponent<Deconstructable>();
            return removal != null && removal.IsMarkedForDeconstruction() ? removal : null;
        }

        private static IEnumerable<BuildingComplete> RemovalsIn(HashSet<int> cells)
        {
            return cells.SelectMany(cell => CompletedAt(cell, true, allLayers: true))
                .Distinct().Where(building => PendingRemoval(building) != null);
        }

        private static bool InWorld(Building building, int worldId)
        {
            int cell = building.GetCell();
            return Grid.IsValidCell(cell) && Grid.WorldIdx[cell] == worldId;
        }

        private static IEnumerable<BuildingComplete> WorldRemovals(int worldId)
        {
            return Components.BuildingCompletes.Items.Where(building =>
                building != null && InWorld(building, worldId) && PendingRemoval(building) != null);
        }

        private static int BuildingOrderPriority(Component task)
        {
            var removal = task as Deconstructable;
            if (removal != null && removal.chore != null)
            {
                int priority = removal.chore.masterPriority.priority_value;
                return priority >= 1 && priority <= 9 ? priority : 5;
            }
            return GetPriority(task);
        }

        private static bool SetRemovalPriority(Deconstructable removal, int priority)
        {
            if (removal == null || removal.chore == null)
            {
                return false;
            }
            // RUNTIME: the active deconstruction chore uses masterPriority independently of other building chores.
            // Check the priority overlay and verify another chore on the same building keeps its old priority.
            removal.chore.masterPriority = new PrioritySetting(PriorityScreen.PriorityClass.basic, priority);
            return true;
        }

        private static JObject InspectBuildingOrder(Building building, string type, Component task)
        {
            return new JObject
            {
                ["type"] = type, ["priority"] = BuildingOrderPriority(task), ["building"] = building.Def.PrefabID
            };
        }

        private static OrderEntry BuildingOrder(Building building, string type, int rank, Workable task)
        {
            // RUNTIME: GetExtents is the rotated footprint and Workable progress is a fraction.
            // Compare list coordinates and progress with the blueprint and the work bar.
            var area = building.GetExtents();
            var json = Footprint(area.x, area.y, area.width, area.height);
            int priority = BuildingOrderPriority(task);
            json["type"] = type;
            json["building"] = building.Def.PrefabID;
            json["priority"] = priority;
            json["progress_pct"] = Math.Max(0.0, Math.Min(100.0, task.GetPercentComplete() * 100.0));
            json["status"] = GetStatusItems(task);
            return new OrderEntry { Priority = priority, TypeRank = rank, X = area.x, Y = area.y, Json = json };
        }

        public JObject Deconstruct(IList<GridPoint> cells, bool includeUtilities)
        {
            var world = ClusterManager.Instance.activeWorld;
            var skipped = new SkippedCells();
            var marked = new HashSet<BuildingComplete>();
            foreach (var point in cells)
            {
                int cell = Grid.XYToCell(point.X, point.Y);
                if (!IsExplored(cell))
                {
                    skipped.Add(point, "unexplored");
                    continue;
                }
                bool found = false, alreadyMarked = false, affected = false;
                foreach (var building in CompletedAt(cell, includeUtilities))
                {
                    found = true;
                    var deconstructable = building.GetComponent<Deconstructable>();
                    if (marked.Contains(building))
                    {
                        affected = true;
                    }
                    else if (deconstructable != null && deconstructable.IsMarkedForDeconstruction())
                    {
                        alreadyMarked = true;
                    }
                    else if (deconstructable != null && deconstructable.allowDeconstruction
                        && building.GetComponent<Telepad>() == null)
                    {
                        // RUNTIME: QueueDeconstruction(true) follows the player's normal marking behavior.
                        deconstructable.QueueDeconstruction(true);
                        if (deconstructable.IsMarkedForDeconstruction())
                        {
                            marked.Add(building);
                            affected = true;
                            RememberPendingOrder(world, cell);
                        }
                    }
                }
                if (!affected)
                {
                    skipped.Add(point, alreadyMarked ? "already_marked" : found ? "not_deconstructable" : "no_building");
                }
            }
            return skipped.Result("affected", marked.Count);
        }
    }
}
