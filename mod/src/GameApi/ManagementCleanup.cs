using System;
using System.Collections.Generic;
using System.Linq;
using System.Reflection;
using Newtonsoft.Json.Linq;
using UnityEngine;

namespace OniAiBridge.GameApi
{
    public sealed partial class OniGameApi
    {
        private static readonly FieldInfo ClearMarked = typeof(Clearable).GetField("isMarkedForClear", BindingFlags.Instance | BindingFlags.NonPublic);
        private static readonly MethodInfo MopDrag = typeof(MopTool).GetMethod("OnDragTool", BindingFlags.Instance | BindingFlags.NonPublic);
        private static readonly MethodInfo CancelMop = typeof(Moppable).GetMethod("OnCancel", BindingFlags.Instance | BindingFlags.NonPublic);

        private static bool IsClearMarked(Clearable clear)
        {
            if (ClearMarked == null) throw new MissingFieldException("Clearable.isMarkedForClear");
            return (bool)ClearMarked.GetValue(clear);
        }

        private static bool VisiblePickup(Pickupable pickup, int? worldId = null)
        {
            return pickup != null && pickup.storage == null && pickup.Clearable != null
                && EntityId(pickup).HasValue && VisibleCell(pickup.GetCell(), worldId);
        }

        private static bool VisiblePlant(HarvestDesignatable plant, int? worldId = null)
        {
            return plant != null && EntityId(plant).HasValue && VisibleCell(CellOf(plant.gameObject), worldId);
        }

        private static JObject CleanupRow(Component component, int cell, string kind, bool marked, bool available)
        {
            var point = Position(cell);
            var selectable = component.GetComponent<KSelectable>();
            return new JObject { ["instance_id"] = EntityId(component).Value, ["id"] = EntityPrefab(component),
                ["name"] = GameText.Clean(selectable == null ? EntityPrefab(component) : selectable.GetName()), ["x"] = point.X, ["y"] = point.Y,
                ["kind"] = kind, ["marked"] = marked, ["priority"] = ObjectPriority(component),
                ["available"] = available };
        }

        private static JObject PickupRow(Pickupable pickup)
        {
            return CleanupRow(pickup, pickup.GetCell(), "sweep", IsClearMarked(pickup.Clearable), pickup.Clearable.isClearable);
        }

        private static JObject PlantRow(HarvestDesignatable plant)
        {
            var row = CleanupRow(plant, CellOf(plant.gameObject), "harvest", plant.MarkedForHarvest, plant.CanBeHarvested());
            row["auto_harvest"] = plant.HarvestWhenReady;
            return row;
        }

        public JObject CleanupList(int? worldId, PageRequest page)
        {
            var world = WorldFor(worldId);
            var items = Components.Pickupables.Items.Where(p => VisiblePickup(p, world.id)).Select(PickupRow)
                .Concat(Components.HarvestDesignatables.Items.Where(p => VisiblePlant(p, world.id)).Select(PlantRow))
                .OrderBy(r => (string)r["kind"], StringComparer.Ordinal).ThenBy(r => (int)r["instance_id"]).ToList();
            var result = PageItems(items, page);
            result["world_id"] = world.id;
            return result;
        }

        private static void RequireCleanupPriority(Component component, int? priority)
        {
            if (priority.HasValue && component.GetComponent<Prioritizable>() == null)
                throw Unavailable("no_priority");
        }

        public JObject SetCleanup(string kind, int id, bool marked, int? priority, bool? autoHarvest = null)
        {
            if (kind == "sweep")
            {
                var pickup = Components.Pickupables.Items.FirstOrDefault(p => VisiblePickup(p) && EntityId(p) == id);
                if (pickup == null) throw UnknownEntity("instance_id", new JValue(id));
                var clear = pickup.Clearable;
                RequireCleanupPriority(pickup, priority);
                if (marked && !clear.isClearable) throw Unavailable("cleanup_unavailable");
                if (marked && !IsClearMarked(clear)) clear.MarkForClear();
                else if (!marked && IsClearMarked(clear)) clear.CancelClearing();
                if (priority.HasValue) ApplyPriority(pickup, priority.Value);
                return PickupRow(pickup);
            }
            var plant = Components.HarvestDesignatables.Items.FirstOrDefault(p => VisiblePlant(p) && EntityId(p) == id);
            if (plant == null) throw UnknownEntity("instance_id", new JValue(id));
            RequireCleanupPriority(plant, priority);
            if (marked && !plant.CanBeHarvested()) throw Unavailable("cleanup_unavailable");
            if (marked && !plant.MarkedForHarvest) plant.MarkForHarvest();
            else if (!marked && plant.MarkedForHarvest)
            {
                // RUNTIME: cancel the current harvest chore without altering harvest-when-ready preference.
                var harvest = plant.GetComponent<Harvestable>();
                if (harvest == null) throw Unavailable("cleanup_unavailable");
                harvest.ForceCancelHarvest();
                plant.MarkedForHarvest = false;
            }
            if (autoHarvest.HasValue) plant.SetHarvestWhenReady(autoHarvest.Value);
            if (priority.HasValue) ApplyPriority(plant, priority.Value);
            return PlantRow(plant);
        }

        public JObject InspectMop(IList<GridPoint> cells)
        {
            var items = new JArray();
            foreach (var point in cells)
            {
                int cell = Grid.XYToCell(point.X, point.Y);
                var row = new JObject { ["x"] = point.X, ["y"] = point.Y, ["explored"] = IsExplored(cell) };
                if (IsExplored(cell))
                {
                    var obj = Grid.Objects[cell, (int)ObjectLayer.MopPlacer];
                    var moppable = obj == null ? null : obj.GetComponent<Moppable>();
                    row["marked"] = moppable != null;
                    row["priority"] = moppable == null ? JValue.CreateNull() : ObjectPriority(moppable);
                }
                items.Add(row);
            }
            return new JObject { ["cells"] = items, ["count"] = cells.Count };
        }

        public JObject Mop(IList<GridPoint> cells, bool marked, int priority)
        {
            if (marked && (MopTool.Instance == null || DebugHandler.InstantBuildMode))
                throw Unavailable("cleanup_unavailable");
            if (MopDrag == null || CancelMop == null) throw new MissingMethodException("MopTool/Moppable");
            var skipped = new SkippedCells();
            int affected = 0;
            foreach (var point in cells)
            {
                int cell = Grid.XYToCell(point.X, point.Y);
                if (!VisibleCell(cell)) { skipped.Add(point, "unexplored"); continue; }
                var obj = Grid.Objects[cell, (int)ObjectLayer.MopPlacer];
                var moppable = obj == null ? null : obj.GetComponent<Moppable>();
                if (marked)
                {
                    if (moppable != null) { skipped.Add(point, "already_marked"); continue; }
                    if (!Grid.Element[cell].IsLiquid) { skipped.Add(point, "invalid_location"); continue; }
                    // RUNTIME: OnDragTool is the normal marking path and does not require an active mouse drag.
                    // Debug instant build is excluded because that mode may remove water immediately.
                    MopDrag.Invoke(MopTool.Instance, new object[] { cell, 0 });
                    obj = Grid.Objects[cell, (int)ObjectLayer.MopPlacer];
                    moppable = obj == null ? null : obj.GetComponent<Moppable>();
                    if (moppable == null) { skipped.Add(point, "invalid_location"); continue; }
                    ApplyPriority(moppable, priority);
                }
                else
                {
                    if (moppable == null) { skipped.Add(point, "not_marked"); continue; }
                    // RUNTIME: game's cancellation callback removes the placer and chore.
                    CancelMop.Invoke(moppable, null);
                }
                affected++;
            }
            return skipped.Result("affected", affected);
        }
    }
}
