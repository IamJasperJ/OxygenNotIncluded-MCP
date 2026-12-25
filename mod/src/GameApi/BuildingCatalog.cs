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
        private static bool IsAvailable(BuildingDef def)
        {
            if (!DlcManager.IsCorrectDlcSubscribed(def) || !def.ShouldShowInBuildMenu() || PlanScreen.Instance == null)
            {
                return false;
            }
            // RUNTIME: Materials denotes an unlocked entry with insufficient stock. Check against the menu
            // with unresearched, hidden and material-starved buildings, including sandbox and rocket worlds.
            var state = PlanScreen.Instance.GetBuildableState(def);
            return state != PlanScreen.RequirementsState.Invalid && state != PlanScreen.RequirementsState.Tech;
        }

        private static BuildingDef LookupBuilding(string id)
        {
            var def = Assets.GetBuildingDef(id);
            return def != null && string.Equals(def.PrefabID, id, StringComparison.Ordinal) ? def : null;
        }

        private static BuildingDef FindBuilding(string id)
        {
            var def = LookupBuilding(id);
            return def ?? throw UnknownBuilding(id);
        }

        private static RpcException UnknownBuilding(string id)
        {
            return new RpcException(-32004, "未知的建筑 ID", new JObject { ["building"] = id });
        }

        private static JObject BuildingInfo(BuildingDef def, bool available)
        {
            return new JObject
            {
                ["id"] = def.PrefabID,
                ["name"] = GameText.Clean(def.Name),
                ["w"] = def.WidthInCells,
                ["h"] = def.HeightInCells,
                ["available"] = available
            };
        }

        public JObject ListBuildings(bool onlyAvailable, string query)
        {
            var buildings = new JArray();
            foreach (var def in Assets.BuildingDefs.OrderBy(def => def.PrefabID, StringComparer.Ordinal))
            {
                bool available = IsAvailable(def);
                if ((!onlyAvailable || available) &&
                    (def.PrefabID.IndexOf(query, StringComparison.OrdinalIgnoreCase) >= 0
                    || GameText.Clean(def.Name).IndexOf(query, StringComparison.OrdinalIgnoreCase) >= 0))
                {
                    buildings.Add(BuildingInfo(def, available));
                }
            }
            return new JObject { ["buildings"] = buildings };
        }

        private static List<Tag>[] MaterialOptions(BuildingDef def, WorldContainer world)
        {
            var categories = def.MaterialCategory ?? Array.Empty<string>();
            var result = new List<Tag>[categories.Length];
            var discovery = DiscoveredResources.Instance;
            for (int i = 0; i < categories.Length; i++)
            {
                // RUNTIME: MaterialSelector.GetValidMaterials expands composite '&' categories (e.g. BuildableRaw&BuildingWood)
                // and omits disabled elements; verify against the build menu for Ladder, Tile, and composite-material buildings.
                var valid = MaterialSelector.GetValidMaterials(new Tag(categories[i]), true);
                var options = new HashSet<Tag>();
                if (valid != null)
                {
                    foreach (var tag in valid)
                    {
                        if (discovery == null || discovery.IsDiscovered(tag))
                        {
                            options.Add(tag);
                        }
                    }
                }
                // RUNTIME: GetTotalAmount(tag, false) reads stock on this world including inaccessible stores.
                result[i] = options.OrderByDescending(tag => world.worldInventory.GetTotalAmount(tag, false))
                    .ThenBy(tag => tag.Name, StringComparer.Ordinal).ToList();
            }
            return result;
        }

        public JObject GetBuilding(string id)
        {
            var def = FindBuilding(id);
            var world = ClusterManager.Instance.activeWorld;
            var result = BuildingInfo(def, IsAvailable(def));
            var description = GameText.Clean(def.Desc);
            var chars = System.Globalization.StringInfo.ParseCombiningCharacters(description);
            result["description"] = chars.Length > 300 ? description.Substring(0, chars[299]) + "…" : description;
            result["placement"] = def.BuildLocationRule.ToString();
            result["rotations"] = def.PermittedRotations.ToString();
            result["is_utility"] = IsUtilityLayer(def.ObjectLayer);
            var slots = MaterialOptions(def, world);
            var materials = new JArray();
            for (int i = 0; i < slots.Length; i++)
            {
                var options = new JArray();
                foreach (var tag in slots[i])
                {
                    var element = ElementLoader.FindElementByTag(tag);
                    options.Add(new JObject
                    {
                        ["id"] = tag.Name,
                        ["name"] = GameText.Clean(element == null ? tag.Name : element.name),
                        ["available_kg"] = world.worldInventory.GetTotalAmount(tag, false)
                    });
                }
                materials.Add(new JObject { ["mass_kg"] = def.Mass[i], ["options"] = options });
            }
            result["materials"] = materials;
            var generator = def.BuildingComplete == null ? null : def.BuildingComplete.GetComponent<Generator>();
            // RUNTIME: prefab BaseWattageRating is readable before spawn; compare against the generator tooltip.
            result["power_w"] = new JObject
            {
                ["consumes"] = def.EnergyConsumptionWhenActive,
                ["generates"] = generator == null ? 0f : generator.BaseWattageRating
            };
            return result;
        }
    }
}
