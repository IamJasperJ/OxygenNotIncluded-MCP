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
        private static RpcException UnknownEntity(string field, JToken value)
        {
            return new RpcException(-32007, "未知或不可见的 ID", new JObject { ["field"] = field, ["value"] = value });
        }

        private static RpcException Unavailable(string reason)
        {
            return new RpcException(-32008, "当前状态不允许操作", new JObject { ["reason"] = reason });
        }

        private static JObject PageItems(IList<JObject> items, PageRequest page)
        {
            return new JObject {
                ["total"] = items.Count, ["offset"] = page.Offset,
                ["truncated"] = (long)page.Offset + page.Limit < items.Count,
                ["items"] = new JArray(items.Skip(page.Offset).Take(page.Limit))
            };
        }

        private static bool Matches(string query, string id, string name)
        {
            return (id ?? "").IndexOf(query, StringComparison.OrdinalIgnoreCase) >= 0
                || (name ?? "").IndexOf(query, StringComparison.OrdinalIgnoreCase) >= 0;
        }

        private static WorldContainer WorldFor(int? id)
        {
            if (!id.HasValue) return ClusterManager.Instance.activeWorld;
            var world = ClusterManager.Instance.WorldContainers.FirstOrDefault(w => w != null && w.id == id.Value);
            if (world == null || (!world.IsDiscovered && world != ClusterManager.Instance.activeWorld))
                throw UnknownEntity("world_id", new JValue(id.Value));
            return world;
        }

        private static int? WorldOf(int cell)
        {
            if (!Grid.IsValidCell(cell)) return null;
            int id = Grid.WorldIdx[cell];
            return id == ClusterManager.INVALID_WORLD_IDX ? (int?)null : id;
        }

        private static bool VisibleCell(int cell, int? worldId = null)
        {
            return Grid.IsValidCell(cell) && IsExplored(cell)
                && (!worldId.HasValue || WorldOf(cell) == worldId);
        }

        private static string WorldName(WorldContainer world)
        {
            return GameText.Clean(string.IsNullOrEmpty(world.overrideName) ? world.worldName : world.overrideName);
        }

        private static JObject WorldInfo(WorldContainer world)
        {
            var offset = world.WorldOffset;
            var size = world.WorldSize;
            return new JObject {
                ["id"] = world.id, ["name"] = WorldName(world), ["x"] = offset.x, ["y"] = offset.y,
                ["w"] = size.x, ["h"] = size.y, ["is_module_interior"] = world.IsModuleInterior
            };
        }

        public JObject Worlds()
        {
            return new JObject {
                ["active_world_id"] = ClusterManager.Instance.activeWorldId,
                ["worlds"] = new JArray(ClusterManager.Instance.WorldContainers
                    .Where(w => w != null && (w.IsDiscovered || w == ClusterManager.Instance.activeWorld))
                    .OrderBy(w => w.id).Select(WorldInfo))
            };
        }

        public JObject SelectWorld(int worldId)
        {
            WorldFor(worldId);
            // RUNTIME: ensure SetActiveWorld commits the UI world selection and returns the new id.
            ClusterManager.Instance.SetActiveWorld(worldId);
            return new JObject { ["active_world_id"] = ClusterManager.Instance.activeWorldId };
        }

        private static bool IsConcreteResource(Tag tag)
        {
            return ElementLoader.FindElementByTag(tag) != null || Assets.TryGetPrefab(tag) != null;
        }

        private static string MaterialName(Tag tag)
        {
            var element = ElementLoader.FindElementByTag(tag);
            if (element != null) return GameText.Clean(element.name);
            var prefab = Assets.TryGetPrefab(tag);
            var selectable = prefab == null ? null : prefab.GetComponent<KSelectable>();
            return GameText.Clean(selectable == null ? tag.Name : selectable.GetName());
        }

        public JObject Resources(int? worldId, string query, IList<string> tags, PageRequest page)
        {
            var world = WorldFor(worldId);
            var inventory = world.worldInventory;
            bool ready = inventory != null && inventory.HasValidCount;
            var amounts = ready ? inventory.GetAccessibleAmounts() : null;
            ready = ready && amounts != null;
            var known = new HashSet<Tag>();
            if (DiscoveredResources.Instance != null)
            {
                var discovered = DiscoveredResources.Instance.GetDiscovered();
                if (discovered != null) known.UnionWith(discovered);
            }
            if (amounts != null) known.UnionWith(amounts.Keys);
            // Exclude inventory category aggregate tags (e.g. BuildableAny, Edible) unless explicitly requested in tags.
            var filtered = known.Where(tag => tags != null ? tags.Contains(tag.Name) : IsConcreteResource(tag))
                .Select(tag => new { Tag = tag, Name = MaterialName(tag) })
                .Where(item => Matches(query, item.Tag.Name, item.Name))
                .OrderBy(item => item.Tag.Name, StringComparer.Ordinal).ToList();
            var items = new JArray();
            foreach (var item in filtered.Skip(page.Offset).Take(page.Limit))
            {
                var tag = item.Tag;
                float accessible = 0;
                if (amounts != null) amounts.TryGetValue(tag, out accessible);
                // RUNTIME: inventory GetTotalAmount and GetAccessibleAmounts use kilograms and exclude related worlds.
                items.Add(new JObject {
                    ["id"] = tag.Name, ["name"] = item.Name,
                    ["total_kg"] = ready ? new JValue(inventory.GetTotalAmount(tag, false)) : JValue.CreateNull(),
                    ["accessible_kg"] = ready ? new JValue(accessible) : JValue.CreateNull()
                });
            }
            // RUNTIME: Grid position of stored Edible belongs to the target world; compare to ration UI.
            double food = Components.Edibles.Items.Where(e => e != null && WorldOf(CellOf(e.gameObject)) == world.id)
                .Sum(e => (double)e.Calories / 1000.0);
            return new JObject {
                ["world_id"] = world.id, ["inventory_ready"] = ready, ["food_calories_kcal"] = food,
                ["total"] = filtered.Count, ["offset"] = page.Offset,
                ["truncated"] = (long)page.Offset + page.Limit < filtered.Count, ["items"] = items
            };
        }

        private static int? EntityId(Component component)
        {
            var prefab = component.GetComponent<KPrefabID>();
            return prefab == null || prefab.InstanceID == KPrefabID.InvalidInstanceID ? (int?)null : prefab.InstanceID;
        }

        private static string EntityPrefab(Component component)
        {
            var prefab = component.GetComponent<KPrefabID>();
            return prefab == null ? "" : prefab.PrefabTag.Name;
        }

        private static bool VisibleBuilding(BuildingComplete building, int? worldId = null)
        {
            return building != null && EntityId(building).HasValue && building.PlacementCells != null
                && building.PlacementCells.Any(cell => VisibleCell(cell, worldId));
        }

        private static BuildingComplete BuildingFor(int id)
        {
            var building = Components.BuildingCompletes.Items.FirstOrDefault(b => b != null && EntityId(b) == id);
            if (!VisibleBuilding(building)) throw UnknownEntity("instance_id", new JValue(id));
            return building;
        }

        private static JToken ObjectPriority(Component component)
        {
            var prioritizable = component.GetComponent<Prioritizable>();
            return prioritizable == null ? JValue.CreateNull() : new JValue(GetPriority(component));
        }

        private static JObject BuildingRow(BuildingComplete building)
        {
            var ext = building.GetExtents();
            var assigned = building.GetComponent<Assignable>();
            return new JObject {
                ["instance_id"] = EntityId(building).Value, ["id"] = building.Def.PrefabID,
                ["name"] = GameText.Clean(building.Def.Name), ["x"] = ext.x, ["y"] = ext.y,
                ["w"] = ext.width, ["h"] = ext.height, ["priority"] = ObjectPriority(building),
                ["status"] = GetStatusItems(building), ["can_assign"] = assigned != null && assigned.CanBeAssigned,
                ["power_consumption_w"] = building.Def.EnergyConsumptionWhenActive
            };
        }

        public JObject Buildings(int? worldId, string query, PageRequest page)
        {
            var world = WorldFor(worldId);
            var buildings = Components.BuildingCompletes.Items.Where(b => VisibleBuilding(b, world.id)
                && Matches(query, b.Def.PrefabID, GameText.Clean(b.Def.Name)))
                .OrderBy(b => EntityId(b).Value).ToList();
            var items = new JArray(buildings.Skip(page.Offset).Take(page.Limit).Select(BuildingRow));
            return new JObject { ["world_id"] = world.id, ["total"] = buildings.Count,
                ["offset"] = page.Offset, ["truncated"] = (long)page.Offset + page.Limit < buildings.Count,
                ["items"] = items };
        }

        private static int? AssignedId(Assignable assignable)
        {
            if (assignable == null || !assignable.IsAssigned()) return null;
            foreach (var dupe in Components.LiveMinionIdentities.Items)
            {
                var proxy = dupe.assignableProxy == null ? null : dupe.assignableProxy.Get();
                if (assignable.IsAssignedTo(dupe) || (proxy != null && assignable.IsAssignedTo(proxy)))
                    return DuplicantId(dupe);
            }
            return null;
        }

        private static JObject StorageRow(Storage storage, int index)
        {
            var amounts = new SortedDictionary<string, double>(StringComparer.Ordinal);
            foreach (var item in storage.items)
            {
                if (item == null) continue;
                var prefab = item.GetComponent<KPrefabID>();
                var element = item.GetComponent<PrimaryElement>();
                if (prefab == null || element == null) continue;
                string id = prefab.PrefabTag.Name;
                double previous;
                amounts.TryGetValue(id, out previous);
                amounts[id] = previous + element.Mass;
            }
            // RUNTIME: Storage.MassStored and Capacity are kg; compare to storage UI.
            return new JObject { ["index"] = index, ["capacity_kg"] = storage.Capacity(), ["mass_kg"] = storage.MassStored(),
                ["filter_tags"] = storage.storageFilters == null ? new JArray() : new JArray(storage.storageFilters.Select(tag => tag.Name)),
                ["only_fetch_marked"] = storage.GetOnlyFetchMarkedItems(),
                ["can_set_only_fetch_marked"] = storage.allowSettingOnlyFetchMarkedItems,
                ["items"] = new JArray(amounts.Select(kv => new JObject { ["id"] = kv.Key, ["mass_kg"] = kv.Value })) };
        }

        private static JArray RecipeList(ComplexFabricator fabricator)
        {
            var rows = new JArray();
            var recipes = fabricator.GetRecipes();
            if (recipes == null) return rows;
            foreach (var recipe in recipes)
            {
                if (recipe == null) continue;
                int queueCount = fabricator.GetRecipeQueueCount(recipe);
                var ingredients = new JArray();
                if (recipe.ingredients != null)
                {
                    foreach (var item in recipe.ingredients)
                    {
                        if (item == null) continue;
                        ingredients.Add(new JObject { ["id"] = item.material.Name, ["amount"] = item.amount });
                    }
                }
                var results = new JArray();
                if (recipe.results != null)
                {
                    foreach (var item in recipe.results)
                    {
                        if (item == null) continue;
                        results.Add(new JObject { ["id"] = item.material.Name, ["amount"] = item.amount });
                    }
                }
                rows.Add(new JObject {
                    ["id"] = recipe.id,
                    ["name"] = GameText.Clean(recipe.GetUIName(false)),
                    ["queue_count"] = queueCount == ComplexFabricator.QUEUE_INFINITE ? -1 : queueCount,
                    ["unlocked"] = recipe.IsRequiredTechOrPOIUnlocked(),
                    ["time_s"] = recipe.time,
                    ["ingredients"] = ingredients,
                    ["results"] = results
                });
            }
            return rows;
        }

        private static JToken StorageFilterInfo(TreeFilterable filter)
        {
            if (filter == null) return JValue.CreateNull();
            var accepted = filter.AcceptedTags ?? new HashSet<Tag>();
            return new JObject {
                ["accepted_tags"] = new JArray(accepted.Select(t => t.Name).OrderBy(t => t, StringComparer.Ordinal))
            };
        }

        private static HashSet<string> ElementFilterOptions(Filterable filter)
        {
            var options = new HashSet<string>(StringComparer.Ordinal);
            var map = filter.GetTagOptions();
            if (map != null)
            {
                foreach (var pair in map)
                {
                    if (pair.Value == null) continue;
                    foreach (var tag in pair.Value) options.Add(tag.Name);
                }
            }
            return options;
        }

        private static JToken ElementFilterInfo(Filterable filter)
        {
            if (filter == null) return JValue.CreateNull();
            var selected = filter.SelectedTag;
            var options = ElementFilterOptions(filter);
            return new JObject {
                ["selected_tag"] = selected.IsValid && !string.IsNullOrEmpty(selected.Name) ? (JToken)selected.Name : JValue.CreateNull(),
                ["options"] = new JArray(options.OrderBy(t => t, StringComparer.Ordinal))
            };
        }

        public JObject InspectBuilding(int id)
        {
            var building = BuildingFor(id);
            var row = BuildingRow(building);
            var toggle = building.GetComponent<BuildingEnabledButton>();
            var operational = building.GetComponent<Operational>();
            var fabricator = building.GetComponent<ComplexFabricator>();
            var treeFilter = building.GetComponent<TreeFilterable>();
            var elementFilter = building.GetComponent<Filterable>();
            row["world_id"] = WorldOf(building.GetCell());
            row["storages"] = new JArray(building.GetComponents<Storage>().Select(StorageRow));
            row["assigned_duplicant_id"] = AssignedId(building.GetComponent<Assignable>());
            row["enabled"] = toggle == null ? JValue.CreateNull() : new JValue(toggle.IsEnabled);
            row["waiting_for_disable"] = toggle == null ? JValue.CreateNull() : new JValue(toggle.WaitingForDisable);
            row["operational"] = operational == null ? JValue.CreateNull() : new JValue(operational.IsOperational);
            row["recipes"] = fabricator == null ? JValue.CreateNull() : (JToken)RecipeList(fabricator);
            row["storage_filter"] = StorageFilterInfo(treeFilter);
            row["element_filter"] = ElementFilterInfo(elementFilter);
            row["plantable"] = PlantableInfo(building);
            row["controls"] = ControlsInfo(building);
            return row;
        }

        public JObject SetBuildingPriority(int id, int priority)
        {
            var building = BuildingFor(id);
            if (building.GetComponent<Prioritizable>() == null) throw Unavailable("no_priority");
            ApplyPriority(building, priority);
            return new JObject { ["instance_id"] = id, ["priority"] = ObjectPriority(building) };
        }

        public JObject SetStoragePolicy(int id, int storageIndex, bool onlyFetchMarked)
        {
            var building = BuildingFor(id);
            var storages = building.GetComponents<Storage>();
            if (storageIndex < 0 || storageIndex >= storages.Length)
                throw UnknownEntity("storage_index", new JValue(storageIndex));
            var storage = storages[storageIndex];
            if (!storage.allowSettingOnlyFetchMarkedItems) throw Unavailable("storage_policy_unavailable");
            storage.SetOnlyFetchMarkedItems(onlyFetchMarked);
            return new JObject { ["instance_id"] = id, ["storage_index"] = storageIndex,
                ["only_fetch_marked"] = storage.GetOnlyFetchMarkedItems() };
        }

        public JObject AssignBuilding(int id, int? duplicantId)
        {
            var building = BuildingFor(id);
            var dupe = duplicantId.HasValue ? DuplicantFor(duplicantId.Value) : null;
            var assignable = building.GetComponent<Assignable>();
            if (assignable == null || !assignable.CanBeAssigned) throw Unavailable("cannot_assign");
            if (dupe == null) assignable.Unassign();
            else
            {
                // RUNTIME: use the assignable proxy for persistent assignments, compare bed/toilet UI.
                var proxy = dupe.assignableProxy == null ? null : dupe.assignableProxy.Get();
                if (proxy == null || !assignable.CanAssignTo(proxy)) throw Unavailable("cannot_assign");
                assignable.Assign(proxy);
            }
            return new JObject { ["instance_id"] = id, ["assigned_duplicant_id"] = AssignedId(assignable) };
        }

        public JObject SetBuildingEnabled(int id, bool enabled)
        {
            var building = BuildingFor(id);
            var toggle = building.GetComponent<BuildingEnabledButton>();
            if (toggle == null) throw Unavailable("not_toggleable");
            // RUNTIME: IsEnabled setter queues/toggles the building enable state; compare with building side screen.
            toggle.IsEnabled = enabled;
            return new JObject {
                ["instance_id"] = id,
                ["enabled"] = toggle.IsEnabled,
                ["waiting_for_disable"] = toggle.WaitingForDisable
            };
        }

        public JObject SetRecipeQueue(int id, string recipeId, int count)
        {
            var building = BuildingFor(id);
            var fabricator = building.GetComponent<ComplexFabricator>();
            if (fabricator == null) throw Unavailable("no_recipes");
            if (count > ComplexFabricator.MAX_QUEUE_SIZE) throw Protocol.Invalid("count");
            var recipe = fabricator.GetRecipe(recipeId);
            if (recipe == null) throw UnknownEntity("recipe_id", new JValue(recipeId));
            if (count != 0 && !recipe.IsRequiredTechOrPOIUnlocked()) throw Unavailable("recipe_locked");
            int target = count == -1 ? ComplexFabricator.QUEUE_INFINITE : count;
            fabricator.SetRecipeQueueCount(recipe, target);
            int actual = fabricator.GetRecipeQueueCount(recipe);
            return new JObject {
                ["instance_id"] = id,
                ["recipe_id"] = recipe.id,
                ["queue_count"] = actual == ComplexFabricator.QUEUE_INFINITE ? -1 : actual
            };
        }

        public JObject SetStorageFilter(int id, IList<string> tags)
        {
            var building = BuildingFor(id);
            var filter = building.GetComponent<TreeFilterable>();
            if (filter == null) throw Unavailable("no_filter");
            var target = new HashSet<Tag>(tags.Select(t => new Tag(t)));
            filter.UpdateFilters(target);
            var accepted = filter.AcceptedTags ?? new HashSet<Tag>();
            return new JObject {
                ["instance_id"] = id,
                ["accepted_tags"] = new JArray(accepted.Select(t => t.Name).OrderBy(t => t, StringComparer.Ordinal))
            };
        }

        public JObject SetElementFilter(int id, string tag)
        {
            var building = BuildingFor(id);
            var filter = building.GetComponent<Filterable>();
            if (filter == null) throw Unavailable("no_filter");
            var options = ElementFilterOptions(filter);
            if (!options.Contains(tag)) throw UnknownEntity("tag", new JValue(tag));
            filter.SelectedTag = new Tag(tag);
            var selected = filter.SelectedTag;
            return new JObject {
                ["instance_id"] = id,
                ["selected_tag"] = selected.IsValid && !string.IsNullOrEmpty(selected.Name) ? (JToken)selected.Name : JValue.CreateNull()
            };
        }
    }
}
