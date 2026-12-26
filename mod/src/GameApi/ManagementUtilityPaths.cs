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
        private static IUtilityNetworkMgr PathNetworkManager(BuildingDef def)
        {
            var game = Game.Instance;
            if (game == null || def.WidthInCells != 1 || def.HeightInCells != 1) return null;
            if (def.ObjectLayer == ObjectLayer.Wire) return game.electricalConduitSystem;
            if (def.ObjectLayer == ObjectLayer.GasConduit) return game.gasConduitSystem;
            if (def.ObjectLayer == ObjectLayer.LiquidConduit) return game.liquidConduitSystem;
            if (def.ObjectLayer == ObjectLayer.LogicWire) return game.logicCircuitSystem;
            if (def.ObjectLayer == ObjectLayer.SolidConduit) return game.solidConduitSystem;
            return null;
        }

        private static bool IsPathDefinition(BuildingDef def)
        {
            return def.WidthInCells == 1 && def.HeightInCells == 1 &&
                (def.ObjectLayer == ObjectLayer.Wire || def.ObjectLayer == ObjectLayer.GasConduit ||
                 def.ObjectLayer == ObjectLayer.LiquidConduit || def.ObjectLayer == ObjectLayer.LogicWire ||
                 def.ObjectLayer == ObjectLayer.SolidConduit);
        }

        private static bool TryStepDirection(GridPoint from, GridPoint to, out UtilityConnections forward, out UtilityConnections backward)
        {
            int dx = to.X - from.X;
            int dy = to.Y - from.Y;
            if (dx == 1 && dy == 0) { forward = UtilityConnections.Right; backward = UtilityConnections.Left; return true; }
            if (dx == -1 && dy == 0) { forward = UtilityConnections.Left; backward = UtilityConnections.Right; return true; }
            if (dx == 0 && dy == 1) { forward = UtilityConnections.Up; backward = UtilityConnections.Down; return true; }
            if (dx == 0 && dy == -1) { forward = UtilityConnections.Down; backward = UtilityConnections.Up; return true; }
            forward = 0;
            backward = 0;
            return false;
        }

        public JObject BuildUtilityPath(string id, IList<string> materials, int priority, IList<GridPoint> cells)
        {
            var def = FindBuilding(id);
            var world = ClusterManager.Instance.activeWorld;
            var options = MaterialOptions(def, world);
            if (materials != null && (materials.Count != options.Length ||
                materials.Where((name, index) => !options[index].Any(tag => tag.Name == name)).Any()))
                throw Protocol.Invalid("materials");
            if (!IsPathDefinition(def)) throw new RpcException(-32005, "暂不支持此路径建筑");
            if (!IsAvailable(def)) throw new RpcException(-32006, "建筑尚未解锁");
            if (options.Any(slot => slot.Count == 0)) throw Protocol.Invalid("materials");
            var selected = options.Select((slot, index) => materials == null ? slot[0] :
                slot.First(tag => tag.Name == materials[index])).ToList();
            var requested = cells.Select(p => Grid.XYToCell(p.X, p.Y)).ToList();
            if (requested.Any(cell => !VisibleCell(cell, world.id))) throw Unavailable("path_unavailable");
            var networkMgr = PathNetworkManager(def);
            if (networkMgr == null || DebugHandler.InstantBuildMode)
                throw Unavailable("path_unavailable");

            var existing = new HashSet<int>();
            var cellObjects = new Dictionary<int, GameObject>();
            var physicalCells = new HashSet<int>();
            foreach (var plan in ActivePlans().Where(p => p.Def.PrefabID == id))
            {
                foreach (int cell in plan.PlacementCells)
                {
                    existing.Add(cell);
                    cellObjects[cell] = plan.gameObject;
                }
            }
            foreach (int cell in requested)
            {
                var obj = Grid.Objects[cell, (int)def.ObjectLayer];
                var complete = obj == null ? null : obj.GetComponent<BuildingComplete>();
                if (complete != null && complete.Def.PrefabID == id)
                {
                    existing.Add(cell);
                    cellObjects[cell] = complete.gameObject;
                    physicalCells.Add(cell);
                }
            }

            var present = new HashSet<int>();
            var skipped = new SkippedCells();
            int placed = 0, already = 0;
            for (int i = 0; i < cells.Count; i++)
            {
                int cell = requested[i];
                if (existing.Contains(cell))
                {
                    already++;
                    present.Add(cell);
                    continue;
                }
                string reason;
                if (!def.IsValidPlaceLocation(def.BuildingPreview, cell, Orientation.Neutral, false, out reason, true))
                {
                    skipped.Add(cells[i], "invalid_location", reason ?? "");
                    continue;
                }
                var plan = def.TryPlace(def.BuildingPreview, Grid.CellToPosCCC(cell, def.SceneLayer), Orientation.Neutral, selected);
                if (plan == null)
                {
                    skipped.Add(cells[i], "invalid_location", "游戏未能放置路径建造指令");
                    continue;
                }
                ApplyPriority(plan.transform, priority);
                RememberPendingOrder(world, cell);
                placed++;
                present.Add(cell);
                cellObjects[cell] = plan;
            }

            // RUNTIME: Update both networkMgr connections and KAnimGraphTileVisualizer.Connections on
            // blueprints/completed utilities so finished buildings preserve connections after construction.
            for (int i = 1; i < cells.Count; i++)
            {
                int cellA = requested[i - 1];
                int cellB = requested[i];
                UtilityConnections forward, backward;
                if (!present.Contains(cellA) || !present.Contains(cellB) ||
                    !TryStepDirection(cells[i - 1], cells[i], out forward, out backward))
                    continue;
                bool physA = physicalCells.Contains(cellA);
                bool physB = physicalCells.Contains(cellB);
                string failReason;
                if (networkMgr.CanAddConnection(forward, cellA, physA, out failReason) &&
                    networkMgr.CanAddConnection(backward, cellB, physB, out failReason))
                {
                    networkMgr.AddConnection(forward, cellA, physA);
                    networkMgr.AddConnection(backward, cellB, physB);
                    ApplyTileConnection(cellObjects, cellA, forward);
                    ApplyTileConnection(cellObjects, cellB, backward);
                }
            }

            var result = skipped.Result("placed", placed);
            result["already_present"] = already;
            result["materials"] = new JArray(selected.Select(tag => tag.Name));
            result["unexpected"] = new JArray();
            return result;
        }

        private static void ApplyTileConnection(Dictionary<int, GameObject> cellObjects, int cell, UtilityConnections dir)
        {
            GameObject obj;
            if (!cellObjects.TryGetValue(cell, out obj) || obj == null) return;
            var vis = obj.GetComponent<KAnimGraphTileVisualizer>();
            if (vis == null) return;
            vis.UpdateConnections(vis.Connections | dir);
            vis.Refresh();
        }
    }
}
