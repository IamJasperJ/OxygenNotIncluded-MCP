using System;
using System.Collections.Generic;
using System.Linq;
using Newtonsoft.Json.Linq;

namespace OniAiBridge.GameApi
{
    public sealed partial class OniGameApi
    {
        private static MinionIdentity DuplicantFor(int id)
        {
            var dupe = Components.LiveMinionIdentities.Items.FirstOrDefault(d => d != null && DuplicantId(d) == id);
            if (dupe == null) throw UnknownEntity("duplicant_id", new JValue(id));
            return dupe;
        }

        private JObject DuplicantRow(MinionIdentity dupe)
        {
            var row = Duplicant(dupe);
            row["world_id"] = WorldOf(CellOf(dupe.gameObject));
            return row;
        }

        public JObject Duplicants(int? worldId, PageRequest page)
        {
            if (worldId.HasValue) WorldFor(worldId);
            var dupes = Components.LiveMinionIdentities.Items.Where(d => d != null
                && (!worldId.HasValue || WorldOf(CellOf(d.gameObject)) == worldId))
                .OrderBy(DuplicantId).ToList();
            return new JObject { ["world_id"] = worldId, ["total"] = dupes.Count,
                ["offset"] = page.Offset, ["truncated"] = (long)page.Offset + page.Limit < dupes.Count,
                ["items"] = new JArray(dupes.Skip(page.Offset).Take(page.Limit).Select(DuplicantRow)) };
        }

        private static JToken Need(MinionIdentity dupe, Klei.AI.Amount amount)
        {
            // RUNTIME: Lookup returns null for absent needs (e.g. bionics); compare status UI.
            if (amount == null) return JValue.CreateNull();
            var instance = amount.Lookup(dupe);
            if (instance == null || instance.GetMax() <= 0) return JValue.CreateNull();
            return new JValue(Math.Max(0, Math.Min(100, 100.0 * instance.value / instance.GetMax())));
        }

        private static bool SkillCompatible(Database.Skill skill)
        {
            return !skill.deprecated && !skill.Disabled
                && DlcManager.IsCorrectDlcSubscribed(skill.requiredDlcIds, skill.forbiddenDlcIds);
        }

        private static bool Learnable(MinionResume resume, Database.Skill skill)
        {
            // RUNTIME: verify this public game predicate plus points/prerequisites matches the skill screen.
            return resume != null && SkillCompatible(skill) && !resume.HasMasteredSkill(skill.Id)
                && resume.IsAbleToLearnSkill(skill.Id) && resume.HasSkillPointsRequiredForSkill(skill)
                && resume.HasMasteredDirectlyRequiredSkillsForSkill(skill);
        }

        private static bool IsInternalDerivedAttribute(string id)
        {
            return id != null && (
                id.EndsWith("Min", StringComparison.Ordinal) ||
                id.EndsWith("Max", StringComparison.Ordinal) ||
                id.EndsWith("Delta", StringComparison.Ordinal));
        }

        private static bool HasLocalizedName(string text)
        {
            return !string.IsNullOrEmpty(text) && text.IndexOf("MISSING.STRINGS.", StringComparison.Ordinal) < 0;
        }

        private static JObject TraitRow(Klei.AI.Trait trait)
        {
            return new JObject { ["id"] = trait.Id, ["name"] = GameText.Clean(trait.GetName()) };
        }

        public JObject InspectDuplicant(int id, bool includeInternalAttributes = false)
        {
            var dupe = DuplicantFor(id);
            var row = DuplicantRow(dupe);
            var traits = dupe.GetComponent<Klei.AI.Traits>();
            var resume = dupe.GetComponent<MinionResume>();
            var consumer = dupe.GetComponent<ChoreConsumer>();
            var food = dupe.GetComponent<ConsumableConsumer>();
            var db = Db.Get();
            row["model"] = dupe.model.Name;
            var traitRows = new JArray();
            if (traits != null)
            {
                foreach (var trait in traits.TraitList)
                {
                    if (trait == null || trait.Disabled) continue;
                    string traitName = GameText.Clean(trait.GetName());
                    if (!HasLocalizedName(traitName)) continue;
                    traitRows.Add(new JObject { ["id"] = trait.Id, ["name"] = traitName });
                }
            }
            row["traits"] = traitRows;
            var attrs = new JArray();
            foreach (var attr in db.Attributes.resources.OrderBy(a => a.Id, StringComparer.Ordinal))
            {
                if (attr == null || attr.Disabled) continue;
                if (!includeInternalAttributes && IsInternalDerivedAttribute(attr.Id)) continue;
                string attrName = GameText.Clean(attr.Name);
                if (!HasLocalizedName(attrName)) continue;
                // RUNTIME: lookup can be absent for model-specific attributes; total value matches status panel.
                var instance = attr.Lookup(dupe);
                if (instance != null) attrs.Add(new JObject { ["id"] = attr.Id,
                    ["name"] = attrName, ["value"] = instance.GetTotalValue() });
            }
            row["attributes"] = attrs;
            row["needs"] = new JObject { ["bladder_pct"] = Need(dupe, db.Amounts.Bladder),
                ["stamina_pct"] = Need(dupe, db.Amounts.Stamina), ["immune_pct"] = Need(dupe, db.Amounts.ImmuneLevel),
                ["radiation_pct"] = Need(dupe, db.Amounts.RadiationBalance) };
            var primary = dupe.GetComponent<PrimaryElement>();
            // RUNTIME: PrimaryElement temperature is Kelvin; disease index is the game index, not a stable ID.
            row["body"] = primary == null ? JValue.CreateNull() : (JToken)new JObject {
                ["temperature_c"] = primary.Temperature - 273.15,
                ["disease_idx"] = primary.DiseaseIdx, ["disease_count"] = primary.DiseaseCount
            };
            row["available_skill_points"] = resume == null ? JValue.CreateNull() : new JValue(resume.AvailableSkillpoints);
            row["skills"] = resume == null ? new JArray() : new JArray(db.Skills.resources
                .Where(SkillCompatible).OrderBy(s => s.Id, StringComparer.Ordinal).Select(s => new JObject {
                    ["id"] = s.Id, ["name"] = GameText.Clean(s.Name), ["description"] = GameText.Clean(s.description),
                    ["tier"] = s.tier, ["prerequisites"] = s.priorSkills == null ? new JArray() : new JArray(s.priorSkills),
                    ["mastered"] = resume.HasMasteredSkill(s.Id), ["learnable"] = Learnable(resume, s)
                }));
            row["work_priorities"] = consumer == null ? new JArray() : new JArray(db.ChoreGroups.resources
                .OrderBy(g => g.Id, StringComparer.Ordinal).Select(g => new JObject {
                    ["id"] = g.Id, ["name"] = GameText.Clean(g.Name), ["priority"] = consumer.GetPersonalPriority(g),
                    ["disabled"] = consumer.IsChoreGroupDisabled(g)
                }));
            row["forbidden_foods"] = food == null || food.forbiddenTagSet == null ? new JArray() :
                new JArray(food.forbiddenTagSet.Select(t => t.Name).OrderBy(t => t, StringComparer.Ordinal));
            return row;
        }

        public JObject DuplicantReachability(int id, IList<GridPoint> cells)
        {
            var dupe = DuplicantFor(id);
            var navigator = dupe.GetComponent<Navigator>();
            if (navigator == null) throw Unavailable("no_navigator");
            var worldId = WorldOf(CellOf(dupe.gameObject));
            var rows = new JArray();
            foreach (var point in cells)
            {
                int cell = Grid.XYToCell(point.X, point.Y);
                var row = new JObject { ["x"] = point.X, ["y"] = point.Y, ["explored"] = IsExplored(cell) };
                if (IsExplored(cell))
                {
                    // RUNTIME: CanReach uses the navigator's current probe, which may be stale across frames.
                    bool reachable = worldId.HasValue && WorldOf(cell) == worldId && navigator.CanReach(cell);
                    row["reachable"] = reachable;
                    row["navigation_cost"] = reachable ? new JValue(navigator.GetNavigationCost(cell)) : JValue.CreateNull();
                }
                rows.Add(row);
            }
            return new JObject { ["duplicant_id"] = id, ["cells"] = rows, ["count"] = cells.Count };
        }

        public JObject SetWorkPriority(int id, string groupId, int priority)
        {
            var dupe = DuplicantFor(id);
            var group = Db.Get().ChoreGroups.resources.FirstOrDefault(g => g.Id == groupId);
            if (group == null) throw UnknownEntity("chore_group_id", new JValue(groupId));
            var consumer = dupe.GetComponent<ChoreConsumer>();
            if (consumer == null || (priority != 0 && consumer.IsChoreGroupDisabled(group)))
                throw Unavailable("work_disabled");
            consumer.SetPersonalPriority(group, priority);
            return new JObject { ["duplicant_id"] = id, ["chore_group_id"] = groupId,
                ["priority"] = consumer.GetPersonalPriority(group) };
        }

        public JObject LearnSkill(int id, string skillId)
        {
            var dupe = DuplicantFor(id);
            var skill = Db.Get().Skills.resources.FirstOrDefault(s => s.Id == skillId);
            if (skill == null) throw UnknownEntity("skill_id", new JValue(skillId));
            var resume = dupe.GetComponent<MinionResume>();
            if (resume == null) throw Unavailable("skill_unavailable");
            if (!resume.HasMasteredSkill(skillId))
            {
                if (!Learnable(resume, skill)) throw Unavailable("skill_unavailable");
                resume.MasterSkill(skillId);
            }
            return new JObject { ["duplicant_id"] = id, ["skill_id"] = skillId,
                ["mastered"] = resume.HasMasteredSkill(skillId), ["available_skill_points"] = resume.AvailableSkillpoints };
        }

        public JObject MoveDuplicantTo(int id, int x, int y)
        {
            var dupe = DuplicantFor(id);
            int cell = Grid.XYToCell(x, y);
            var navigator = dupe.GetComponent<Navigator>();
            if (navigator == null) throw Unavailable("move_unavailable");
            var worldId = WorldOf(CellOf(dupe.gameObject));
            if (!IsExplored(cell) || !worldId.HasValue || WorldOf(cell) != worldId || !navigator.CanReach(cell))
                throw Unavailable("unreachable");
            var monitor = dupe.GetSMI<MoveToLocationMonitor.Instance>();
            if (monitor == null) throw Unavailable("move_unavailable");
            monitor.MoveToLocation(cell);
            return new JObject { ["duplicant_id"] = id, ["x"] = x, ["y"] = y };
        }

        public JObject SetFoodPermission(int id, string foodId, bool allowed)
        {
            var dupe = DuplicantFor(id);
            var prefab = Assets.TryGetPrefab(new Tag(foodId));
            if (prefab == null || prefab.GetComponent<Edible>() == null)
                throw UnknownEntity("food_id", new JValue(foodId));
            var food = dupe.GetComponent<ConsumableConsumer>();
            if (food == null) throw Unavailable("no_food_rules");
            food.SetPermitted(foodId, allowed);
            return new JObject { ["duplicant_id"] = id, ["food_id"] = foodId, ["allowed"] = food.IsPermitted(foodId) };
        }
    }
}
