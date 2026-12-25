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
        private sealed class RequestObjects
        {
            public readonly Dictionary<int, List<int>> Duplicants = new Dictionary<int, List<int>>();

            public readonly HashSet<int> PendingBuildCells = new HashSet<int>();

            public Dictionary<int, List<BuildingUnderConstruction>> PlansByCell;

            public readonly Dictionary<GameObject, CellObjects> Buildings = new Dictionary<GameObject, CellObjects>();
        }

        // Base only: completed main buildings, solid/plastic foundations, and ladders.
        // Exclude replacement/placement layers and all utility/background layers.
        private static readonly ObjectLayer[] StructureLayers =
        {
            ObjectLayer.Building,
            ObjectLayer.FoundationTile,
            ObjectLayer.PlasticTile,
            ObjectLayer.LadderTile
        };

        private static RequestObjects CaptureObjects(bool includePlans = false)
        {
            var objects = new RequestObjects();
            foreach (var identity in Components.LiveMinionIdentities.Items)
            {
                var obj = identity.gameObject;
                int cell = CellOf(obj);
                List<int> ids;
                if (!objects.Duplicants.TryGetValue(cell, out ids))
                {
                    ids = new List<int>();
                    objects.Duplicants[cell] = ids;
                }
                ids.Add(DuplicantId(identity));
            }
            if (includePlans)
            {
                foreach (var plan in ActivePlans())
                {
                    if (!IsUtilityLayer(plan.Def.ObjectLayer) && plan.Def.ObjectLayer != ObjectLayer.Backwall
                        && (IsStructureLayer(plan.Def.ObjectLayer) || IsStructureLayer(plan.Def.TileLayer)))
                    {
                        objects.PendingBuildCells.UnionWith(plan.PlacementCells);
                    }
                }
            }
            return objects;
        }

        private static CellObjects ClassifyBuilding(GameObject obj, RequestObjects context)
        {
            CellObjects category;
            if (context.Buildings.TryGetValue(obj, out category))
            {
                return category;
            }
            var building = obj.GetComponent<BuildingComplete>();
            category = CellObjects.None;
            if (building != null)
            {
                // RUNTIME: every occupied main-layer cell retains Telepad; compare P to Inspect over the footprint.
                if (building.GetComponent<Telepad>() != null)
                {
                    category = CellObjects.PrintingPod;
                }
                else if (building.Def.IsFoundation) // RUNTIME: tile variants; check solid/mesh/airflow/plastic tiles.
                {
                    category = CellObjects.Tile;
                }
                else
                {
                    var ladder = building.GetComponent<Ladder>();
                    category = ladder != null && !ladder.isPole ? CellObjects.Ladder : CellObjects.Building;
                }
            }
            context.Buildings[obj] = category;
            return category;
        }

        private static bool IsExplored(int cell)
        {
            return Grid.IsVisible(cell); // RUNTIME: debug fog toggle coverage; compare with the visible game screen.
        }

        private static bool IsBuildingTile(int cell)
        {
            // RUNTIME: Grid.Foundation and foundation/solid-tile BuildingCompletes cover constructed/POI tiles and solid doors.
            if (Grid.Foundation[cell])
            {
                return true;
            }
            foreach (var layer in StructureLayers)
            {
                var obj = Grid.Objects[cell, (int)layer];
                if (obj == null)
                {
                    continue;
                }
                var building = obj.GetComponent<BuildingComplete>();
                if (building != null && (building.Def.IsFoundation || building.GetComponent<SimCellOccupier>() != null))
                {
                    return true;
                }
            }
            return false;
        }

        private static string DiseaseId(byte idx, int count)
        {
            if (count <= 0 || idx == byte.MaxValue) return null;
            var diseases = Db.Get() == null ? null : Db.Get().Diseases;
            if (diseases == null || idx >= diseases.Count) return null;
            var disease = diseases[idx];
            return disease == null ? null : disease.Id;
        }

        private CellSnapshot ReadCell(int cell, RequestObjects context, string overlay)
        {
            var result = new CellSnapshot { Explored = IsExplored(cell) };
            if (!result.Explored)
            {
                return result;
            }
            if (overlay == "disease")
            {
                result.DiseaseCount = Grid.DiseaseCount[cell];
                return result;
            }
            if (overlay == "radiation")
            {
                result.RadiationRads = Grid.Radiation[cell];
                return result;
            }
            var element = Grid.Element[cell];
            result.State = element.id == SimHashes.Vacuum ? CellState.Vacuum
                : element.IsSolid ? CellState.Solid : element.IsLiquid ? CellState.Liquid : CellState.Gas;
            if (overlay != "temperature")
            {
                result.BreathableElement = IsBreathable(element.id);
                result.MassKg = Grid.Mass[cell];
            }
            result.TemperatureC = overlay == "base" || overlay == "oxygen" ? 0 : Grid.Temperature[cell] - 273.15;
            if (overlay == "inspect")
            {
                result.DiseaseCount = Grid.DiseaseCount[cell];
                result.RadiationRads = Grid.Radiation[cell];
            }
            if (context == null)
            {
                return result;
            }
            if (context.Duplicants.ContainsKey(cell))
            {
                result.Objects |= CellObjects.Duplicant;
            }
            foreach (var layer in StructureLayers)
            {
                var obj = Grid.Objects[cell, (int)layer]; // RUNTIME: layer/footprint coverage; check stacked buildings.
                if (obj != null)
                {
                    var category = ClassifyBuilding(obj, context);
                    result.Objects |= layer == ObjectLayer.Building ? category
                        : layer == ObjectLayer.LadderTile ? category & CellObjects.Ladder
                        : category & CellObjects.Tile;
                }
            }
            if (context.PendingBuildCells.Contains(cell))
            {
                result.Objects |= CellObjects.BuildOrder;
            }
            if (GetActiveDiggable(cell) != null)
            {
                result.Objects |= CellObjects.DigOrder;
            }
            return result;
        }

        public CellSnapshot[] ReadArea(int x, int y, int width, int height, string overlay)
        {
            PruneCancelledDiggables();
            var context = overlay == "base" ? CaptureObjects(includePlans: true) : null;
            var cells = new CellSnapshot[width * height];
            for (int dy = 0; dy < height; dy++)
            {
                int start = Grid.XYToCell(x, y + dy);
                // RUNTIME: adjacent x coordinates are adjacent cell indices; compare all overlays to Inspect.
                for (int dx = 0; dx < width; dx++)
                {
                    cells[dy * width + dx] = ReadCell(start + dx, context, overlay);
                }
            }
            return cells;
        }

        public JObject Inspect(int x, int y)
        {
            PruneCancelledDiggables();
            return InspectWithContext(x, y, CaptureObjects());
        }

        public JObject InspectMany(IList<GridPoint> cells)
        {
            PruneCancelledDiggables();
            var context = CaptureObjects();
            var requested = new HashSet<int>(cells.Select(point => Grid.XYToCell(point.X, point.Y)));
            context.PlansByCell = new Dictionary<int, List<BuildingUnderConstruction>>();
            foreach (var plan in ActivePlans())
            {
                foreach (int cell in plan.PlacementCells)
                {
                    if (!requested.Contains(cell)) continue;
                    List<BuildingUnderConstruction> entries;
                    if (!context.PlansByCell.TryGetValue(cell, out entries))
                    {
                        entries = new List<BuildingUnderConstruction>();
                        context.PlansByCell[cell] = entries;
                    }
                    entries.Add(plan);
                }
            }
            return new JObject {
                ["cells"] = new JArray(cells.Select(point => InspectWithContext(point.X, point.Y, context))),
                ["count"] = cells.Count
            };
        }

        private JObject InspectWithContext(int x, int y, RequestObjects context)
        {
            int cell = Grid.XYToCell(x, y);
            var result = new JObject
            {
                ["x"] = x,
                ["y"] = y,
                ["explored"] = IsExplored(cell)
            };
            if (!(bool)result["explored"])
            {
                return result;
            }
            var snapshot = ReadCell(cell, null, "inspect");
            var buildings = new JArray();
            var seen = new HashSet<int>();
            var orders = new JArray();
            IEnumerable<BuildingUnderConstruction> plans;
            if (context.PlansByCell == null) plans = ActivePlans().Where(plan => plan.PlacementCells.Contains(cell));
            else
            {
                List<BuildingUnderConstruction> indexed;
                plans = context.PlansByCell.TryGetValue(cell, out indexed)
                    ? (IEnumerable<BuildingUnderConstruction>)indexed : Enumerable.Empty<BuildingUnderConstruction>();
            }
            foreach (var plan in plans)
            {
                orders.Add(InspectBuildingOrder(plan, "build", plan.GetComponent<Constructable>()));
            }
            for (int layer = 0; layer < (int)ObjectLayer.NumLayers; layer++)
            {
                var obj = Grid.Objects[cell, layer];
                if (obj == null || !seen.Add(obj.GetInstanceID()))
                {
                    continue;
                }
                var building = obj.GetComponent<BuildingComplete>();
                if (building == null)
                {
                    continue;
                }
                var removal = PendingRemoval(building);
                if (removal != null)
                {
                    orders.Add(InspectBuildingOrder(building, "deconstruct", removal));
                }
                var prefab = building.GetComponent<KPrefabID>();
                buildings.Add(new JObject
                {
                    ["id"] = prefab.PrefabTag.Name,
                    ["name"] = GameText.Clean(building.Def.Name)
                });
            }
            var diggable = GetActiveDiggable(cell);
            if (diggable != null)
            {
                orders.Add(new JObject
                {
                    ["type"] = "dig",
                    ["priority"] = GetPriority(diggable)
                });
            }
            result["element"] = Grid.Element[cell].id.ToString();
            result["state"] = snapshot.State.ToString().ToLowerInvariant();
            result["mass_kg"] = snapshot.MassKg;
            result["temperature_c"] = snapshot.TemperatureC;
            result["disease_id"] = DiseaseId(Grid.DiseaseIdx[cell], snapshot.DiseaseCount);
            result["disease_count"] = snapshot.DiseaseCount;
            result["radiation_rads"] = snapshot.RadiationRads;
            result["buildings"] = buildings;
            List<int> ids;
            result["duplicants"] = context.Duplicants.TryGetValue(cell, out ids) ? new JArray(ids) : new JArray();
            result["orders"] = orders;
            return result;
        }
    }
}
