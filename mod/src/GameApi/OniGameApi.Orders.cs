using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Linq;
using Newtonsoft.Json.Linq;
using UnityEngine;

namespace OniAiBridge.GameApi
{
    public sealed partial class OniGameApi
    {
        private struct OrderEntry
        {
            public int Priority;

            public int TypeRank;

            public int Y;

            public int X;

            public JObject Json;
        }

        private readonly HashSet<Diggable> cancelledDiggables = new HashSet<Diggable>();

        private void PruneCancelledDiggables()
        {
            cancelledDiggables.RemoveWhere(d => d == null || d.isNull);
        }

        private Diggable GetActiveDiggable(int cell)
        {
            if (!Grid.IsValidCell(cell) || Grid.Objects[cell, (int)ObjectLayer.DigPlacer] == null)
            {
                return null;
            }
            var diggable = Diggable.GetDiggable(cell);
            if (diggable == null || diggable.isNull || cancelledDiggables.Contains(diggable))
            {
                return null;
            }
            return diggable;
        }

        private static int GetPriority(Component component)
        {
            var prioritizable = component == null ? null : component.GetComponent<Prioritizable>();
            if (prioritizable == null)
            {
                return 5;
            }
            // RUNTIME: PrioritySetting.priority_value is 1..9 for PriorityClass.basic; verify priority_value under yellow alert.
            int value = prioritizable.GetMasterPriority().priority_value;
            return value >= 1 && value <= 9 ? value : 5;
        }

        private static void ApplyPriority(Component component, int priority)
        {
            var prioritizable = component == null ? null : component.GetComponent<Prioritizable>();
            if (prioritizable != null)
            {
                prioritizable.SetMasterPriority(new PrioritySetting(PriorityScreen.PriorityClass.basic, priority));
            }
        }

        private static JArray GetStatusItems(Component component)
        {
            var status = new JArray();
            var selectable = component == null ? null : component.GetComponent<KSelectable>();
            var group = selectable == null ? null : selectable.GetStatusItemGroup();
            if (group == null)
            {
                return status;
            }
            // RUNTIME: StatusItemGroup.GetEnumerator() and Entry.GetName() reflect UI status items on pending orders.
            foreach (StatusItemGroup.Entry entry in group)
            {
                if (entry.item == null)
                {
                    continue;
                }
                string text = GameText.Clean(entry.GetName());
                if (!string.IsNullOrEmpty(text))
                {
                    status.Add(text);
                }
            }
            return status;
        }

        public JObject Dig(IList<GridPoint> cells, int priority)
        {
            PruneCancelledDiggables();
            int affected = 0;
            int skippedTotal = 0;
            var reasons = new JObject();
            var skipped = new JArray();
            var world = ClusterManager.Instance.activeWorld;
            int activeWorldAffected = 0;
            foreach (var pt in cells)
            {
                int cell = Grid.XYToCell(pt.X, pt.Y);
                string reason = null;
                if (!IsExplored(cell))
                {
                    reason = "unexplored";
                }
                else if (GetActiveDiggable(cell) != null)
                {
                    reason = "already_marked";
                }
                else if (IsBuildingTile(cell))
                {
                    reason = "is_building";
                }
                else if (!Grid.Solid[cell] || Diggable.Undiggable(Grid.Element[cell]) || !Diggable.IsDiggable(cell))
                {
                    // RUNTIME: Diggable.IsDiggable(cell) and Diggable.Undiggable(Element) match DigTool's diggability rules.
                    reason = "not_diggable";
                }
                if (reason != null)
                {
                    skippedTotal++;
                    reasons[reason] = (reasons[reason] == null ? 0 : (int)reasons[reason]) + 1;
                    if (skipped.Count < 50)
                    {
                        skipped.Add(new JObject
                        {
                            ["x"] = pt.X,
                            ["y"] = pt.Y,
                            ["reason"] = reason
                        });
                    }
                    continue;
                }
                if (Grid.Objects[cell, (int)ObjectLayer.DigPlacer] != null)
                {
                    // Detach any lingering cancel-animation placer so PlaceDig can place the new DigPlacer.
                    Grid.Objects[cell, (int)ObjectLayer.DigPlacer] = null;
                }
                // RUNTIME: DigTool.PlaceDig under DebugHandler.InstantBuildMode:
                // DigTool.OnDragTool checks DebugHandler.InstantBuildMode to call WorldDamage.Instance.DestroyCell,
                // whereas DigTool.PlaceDig directly instantiates a DigPlacer on ObjectLayer.DigPlacer without instant-digging
                // (unless Diggable.OnSpawn completes it in debug mode). Verify with InstantBuildMode both off and on.
                var placer = DigTool.PlaceDig(cell);
                if (placer != null)
                {
                    var diggable = placer.GetComponent<Diggable>();
                    if (diggable != null)
                    {
                        cancelledDiggables.Remove(diggable);
                    }
                    ApplyPriority(placer.transform, priority);
                    affected++;
                    if (world != null && Grid.WorldIdx[cell] == world.id)
                    {
                        activeWorldAffected++;
                    }
                }
                else if (!Grid.Solid[cell])
                {
                    affected++;
                    if (world != null && Grid.WorldIdx[cell] == world.id)
                    {
                        activeWorldAffected++;
                    }
                }
                else
                {
                    skippedTotal++;
                    reasons["not_diggable"] = (reasons["not_diggable"] == null ? 0 : (int)reasons["not_diggable"]) + 1;
                    if (skipped.Count < 50)
                    {
                        skipped.Add(new JObject
                        {
                            ["x"] = pt.X,
                            ["y"] = pt.Y,
                            ["reason"] = "not_diggable"
                        });
                    }
                }
            }
            if (activeWorldAffected > 0 && ordersBaseline && world != null
                && ordersWorld == world && ordersWorldId == world.id)
            {
                lastOrdersCount = Math.Max(lastOrdersCount, activeWorldAffected);
            }
            return new JObject
            {
                ["affected"] = affected,
                ["skipped_total"] = skippedTotal,
                ["reasons"] = reasons,
                ["skipped"] = skipped
            };
        }

        public JObject CancelOrders(IList<GridPoint> cells, ICollection<string> types)
        {
            PruneCancelledDiggables();
            int cancelledDig = 0;
            int cancelledBuild = 0;
            int cancelledDeconstruct = 0;
            var targetCells = new HashSet<int>(cells.Select(point => Grid.XYToCell(point.X, point.Y)));
            if (types.Contains("build"))
            {
                foreach (var plan in PlansIn(targetCells).ToArray())
                {
                    var task = plan.GetComponent<Constructable>();
                    if (task != null)
                    {
                        // RUNTIME: Constructable handles the normal Cancel event. Check its blueprint
                        // disappears and reserved materials are released.
                        task.Trigger((int)GameHashes.Cancel);
                        Plans.Remove(plan);
                        cancelledBuild++;
                    }
                }
            }
            if (types.Contains("deconstruct"))
            {
                foreach (var building in RemovalsIn(targetCells).ToArray())
                {
                    var removal = PendingRemoval(building);
                    if (removal != null)
                    {
                        removal.CancelDeconstruction();
                        cancelledDeconstruct++;
                    }
                }
            }
            bool includeDig = types.Contains("dig");
            foreach (var pt in cells)
            {
                int cell = Grid.XYToCell(pt.X, pt.Y);
                if (includeDig)
                {
                    var diggable = GetActiveDiggable(cell);
                    if (diggable != null)
                    {
                        cancelledDiggables.Add(diggable);
                        // RUNTIME: CancelTool triggers GameHashes.Cancel (2127324410) on the DigPlacer GameObject,
                        // invoking Diggable.OnCancel and CancellableDig.OnCancel without directly destroying the object.
                        diggable.Trigger((int)GameHashes.Cancel, null);
                        cancelledDig++;
                    }
                }
            }
            return new JObject
            {
                ["cancelled"] = new JObject
                {
                    ["dig"] = cancelledDig,
                    ["build"] = cancelledBuild,
                    ["deconstruct"] = cancelledDeconstruct
                }
            };
        }

        public JObject SetPriority(IList<GridPoint> cells, int priority)
        {
            PruneCancelledDiggables();
            int affected = 0;
            foreach (var pt in cells)
            {
                int cell = Grid.XYToCell(pt.X, pt.Y);
                var diggable = GetActiveDiggable(cell);
                if (diggable != null)
                {
                    ApplyPriority(diggable, priority);
                    affected++;
                }
            }
            var targetCells = new HashSet<int>(cells.Select(point => Grid.XYToCell(point.X, point.Y)));
            foreach (var plan in PlansIn(targetCells))
            {
                ApplyPriority(plan, priority);
                affected++;
            }
            foreach (var building in RemovalsIn(targetCells))
            {
                if (SetRemovalPriority(PendingRemoval(building), priority))
                {
                    affected++;
                }
            }
            return new JObject { ["affected"] = affected };
        }

        public JObject ListOrders(ICollection<string> types, int limit)
        {
            PruneCancelledDiggables();
            var world = ClusterManager.Instance.activeWorld;
            int digCount = 0;
            int buildCount = 0;
            int deconstructCount = 0;
            bool includeDig = types.Contains("dig");
            var entries = new List<OrderEntry>();
            var seenCells = new HashSet<int>();
            // Enumerate Components.Diggables.Items (O(active dig orders)) rather than scanning the world grid.
            foreach (var diggable in Components.Diggables.Items)
            {
                if (diggable == null || diggable.isNull || cancelledDiggables.Contains(diggable))
                {
                    continue;
                }
                int cell = CellOf(diggable.gameObject);
                if (!Grid.IsValidCell(cell) || Grid.WorldIdx[cell] != world.id)
                {
                    continue;
                }
                if (Diggable.GetDiggable(cell) != diggable || !seenCells.Add(cell))
                {
                    continue;
                }
                digCount++;
                if (includeDig)
                {
                    var pos = Position(cell);
                    int priority = GetPriority(diggable);
                    // RUNTIME: Diggable.GetPercentComplete() returns 0..1 fraction; verify progress_pct in orders.list.
                    double progress = Math.Max(0.0, Math.Min(100.0, diggable.GetPercentComplete() * 100.0));
                    entries.Add(new OrderEntry
                    {
                        Priority = priority,
                        TypeRank = 2,
                        Y = pos.Y,
                        X = pos.X,
                        Json = new JObject
                        {
                            ["type"] = "dig",
                            ["x"] = pos.X,
                            ["y"] = pos.Y,
                            ["priority"] = priority,
                            ["progress_pct"] = progress,
                            ["reachable"] = diggable.Reachable,
                            ["status"] = GetStatusItems(diggable)
                        }
                    });
                }
            }
            foreach (var plan in ActivePlans().Where(plan => InWorld(plan, world.id)))
            {
                buildCount++;
                if (types.Contains("build"))
                {
                    entries.Add(BuildingOrder(plan, "build", 0, plan.GetComponent<Constructable>()));
                }
            }
            foreach (var building in WorldRemovals(world.id))
            {
                deconstructCount++;
                if (types.Contains("deconstruct"))
                {
                    entries.Add(BuildingOrder(building, "deconstruct", 1, PendingRemoval(building)));
                }
            }
            entries.Sort(CompareOrderEntries);
            bool truncated = entries.Count > limit;
            int count = Math.Min(entries.Count, limit);
            var orders = new JArray();
            for (int i = 0; i < count; i++)
            {
                orders.Add(entries[i].Json);
            }
            return new JObject
            {
                ["counts"] = new JObject
                {
                    ["dig"] = digCount,
                    ["build"] = buildCount,
                    ["deconstruct"] = deconstructCount
                },
                ["orders"] = orders,
                ["truncated"] = truncated
            };
        }

        private static int CompareOrderEntries(OrderEntry left, OrderEntry right)
        {
            int comparison = right.Priority.CompareTo(left.Priority);
            if (comparison != 0)
            {
                return comparison;
            }
            comparison = left.TypeRank.CompareTo(right.TypeRank);
            if (comparison != 0)
            {
                return comparison;
            }
            comparison = left.Y.CompareTo(right.Y);
            return comparison != 0 ? comparison : left.X.CompareTo(right.X);
        }

        private int CountWorldOrders(int worldId)
        {
            PruneCancelledDiggables();
            int count = 0;
            var seenCells = new HashSet<int>();
            foreach (var diggable in Components.Diggables.Items)
            {
                if (diggable == null || diggable.isNull || cancelledDiggables.Contains(diggable))
                {
                    continue;
                }
                int cell = CellOf(diggable.gameObject);
                if (!Grid.IsValidCell(cell) || Grid.WorldIdx[cell] != worldId)
                {
                    continue;
                }
                if (Diggable.GetDiggable(cell) == diggable && seenCells.Add(cell))
                {
                    count++;
                }
            }
            return count + ActivePlans().Count(plan => InWorld(plan, worldId)) + WorldRemovals(worldId).Count();
        }
    }
}
