using System;
using System.Collections.Generic;
using System.Linq;
using Newtonsoft.Json.Linq;
using OniAiBridge.GameApi;
using OniAiBridge.Net;

namespace OniAiBridge.Handlers
{
    public sealed partial class RequestHandlers
    {
        private void RegisterManagementRoutes()
        {
            Register("world.list", p => game.Worlds());
            Register("world.select", p => game.SelectWorld(Protocol.Integer(p, "world_id")));
            Register("world.snapshot", Snapshot);
            Register("world.inspect_many", p => game.InspectMany(ResolveAreaCells(ValidateAreaSyntax(p), 128)));
            Register("resources.list", p => game.Resources(OptionalInt(p, "world_id"),
                StringParam(p, "query", ""), StringList(p, "tags"), Page(p)));
            Register("buildings.list", p => game.Buildings(OptionalInt(p, "world_id"), StringParam(p, "query", ""), Page(p)));
            Register("buildings.inspect", p => game.InspectBuilding(Protocol.Integer(p, "instance_id")));
            Register("buildings.set_priority", p => game.SetBuildingPriority(Protocol.Integer(p, "instance_id"), RequiredPriority(p)));
            Register("buildings.set_storage_policy", p => game.SetStoragePolicy(
                Protocol.Integer(p, "instance_id"), Protocol.Integer(p, "storage_index"), RequiredBool(p, "only_fetch_marked")));
            Register("buildings.assign", AssignBuilding);
            Register("buildings.set_enabled", p => game.SetBuildingEnabled(Protocol.Integer(p, "instance_id"), RequiredBool(p, "enabled")));
            Register("buildings.set_recipe_queue", SetRecipeQueue);
            Register("buildings.set_storage_filter", p => game.SetStorageFilter(Protocol.Integer(p, "instance_id"), RequiredStringList(p, "tags")));
            Register("buildings.set_element_filter", p => game.SetElementFilter(Protocol.Integer(p, "instance_id"), StringParam(p, "tag")));
            Register("buildings.set_planting", SetPlanting);
            Register("buildings.set_control", SetBuildingControl);
            Register("research.list", p => game.ResearchList(StringParam(p, "query", ""), OptionalBool(p, "only_available", false), Page(p)));
            Register("research.select", p => game.SelectResearch(StringParam(p, "tech_id"), OptionalBool(p, "clear_queue", false)));
            Register("research.cancel", p => game.CancelResearch(StringParam(p, "tech_id")));
            Register("duplicants.list", p => game.Duplicants(OptionalInt(p, "world_id"), Page(p)));
            Register("duplicants.inspect", p => game.InspectDuplicant(
                Protocol.Integer(p, "duplicant_id"), OptionalBool(p, "include_internal_attributes", false)));
            Register("duplicants.reachability", p => game.DuplicantReachability(
                Protocol.Integer(p, "duplicant_id"), ResolveAreaCells(ValidateAreaSyntax(p), 128)));
            Register("duplicants.set_work_priority", WorkPriority);
            Register("duplicants.learn_skill", p => game.LearnSkill(Protocol.Integer(p, "duplicant_id"), StringParam(p, "skill_id")));
            Register("duplicants.set_food_permission", p => game.SetFoodPermission(
                Protocol.Integer(p, "duplicant_id"), StringParam(p, "food_id"), RequiredBool(p, "allowed")));
            Register("duplicants.move_to", MoveDuplicantTo);
            Register("rooms.list", p => game.Rooms(OptionalInt(p, "world_id"), Page(p)));
            Register("power.list", p => game.Power(OptionalInt(p, "world_id"), Page(p)));
            Register("power.circuits", p => game.PowerCircuits(OptionalInt(p, "world_id")));
            Register("utilities.inspect", p => game.Utilities(ResolveAreaCells(ValidateAreaSyntax(p), 128)));
            Register("utilities.build_path", BuildUtilityPath);
            Register("cleanup.list", p => game.CleanupList(OptionalInt(p, "world_id"), Page(p)));
            Register("cleanup.set", Cleanup);
            Register("cleanup.mop", Mop);
            Register("cleanup.inspect_mop", p => game.InspectMop(ResolveAreaCells(ValidateAreaSyntax(p), 128)));
            Register("schedules.list", p => game.Schedules());
            Register("schedules.assign", p => game.AssignSchedule(Protocol.Integer(p, "schedule_index"),
                StringParam(p, "expected_name"), Protocol.Integer(p, "duplicant_id")));
            Register("schedules.duplicate", p => game.DuplicateSchedule(Protocol.Integer(p, "schedule_index"),
                StringParam(p, "expected_name"), p["name"] == null ? null : StringParam(p, "name")));
            Register("schedules.set_blocks", p => game.SetScheduleBlocks(Protocol.Integer(p, "schedule_index"),
                StringParam(p, "expected_name"), RequiredStringList(p, "blocks")));
            Register("printing.status", p => game.PrintingStatus());
            Register("printing.open", p => game.OpenPrinting());
            Register("printing.choose_duplicant", p => game.ChooseDuplicant(StringParam(p, "option_id")));
            Register("printing.choose_care_package", p => game.ChooseCarePackage(StringParam(p, "option_id")));
            Register("printing.reject", p => game.RejectPrinting());
            Register("camera.focus", CameraFocus);
        }

        private static int? OptionalInt(JObject p, string field)
        {
            return p[field] == null ? (int?)null : Protocol.Integer(p, field);
        }

        private static bool RequiredBool(JObject p, string field)
        {
            if (p[field] == null || p[field].Type != JTokenType.Boolean)
                throw Protocol.Invalid(field);
            return (bool)p[field];
        }

        private static IList<string> StringList(JObject p, string field)
        {
            if (p[field] == null) return null;
            var values = p[field] as JArray;
            if (values == null || values.Any(v => v.Type != JTokenType.String))
                throw Protocol.Invalid(field);
            return values.Values<string>().ToList();
        }

        private static IList<string> RequiredStringList(JObject p, string field)
        {
            var list = StringList(p, field);
            if (list == null) throw Protocol.Invalid(field);
            return list;
        }

        private JObject SetRecipeQueue(JObject p)
        {
            int id = Protocol.Integer(p, "instance_id");
            string recipeId = StringParam(p, "recipe_id");
            int count = Protocol.Integer(p, "count");
            if (count < -1) throw Protocol.Invalid("count");
            return game.SetRecipeQueue(id, recipeId, count);
        }

        private static PageRequest Page(JObject p)
        {
            int limit = OptionalInt(p, "limit") ?? 100;
            int offset = OptionalInt(p, "offset") ?? 0;
            if (limit < 1 || limit > 500) throw Protocol.Invalid("limit");
            if (offset < 0) throw Protocol.Invalid("offset");
            return new PageRequest { Limit = limit, Offset = offset };
        }

        private JObject Snapshot(JObject p)
        {
            var rect = p["rect"] as JObject;
            if (rect == null) throw Protocol.Invalid("rect");
            int x = Protocol.Integer(rect, "x"), y = Protocol.Integer(rect, "y");
            int w = Protocol.Integer(rect, "w"), h = Protocol.Integer(rect, "h");
            if (w <= 0) throw Protocol.Invalid("w");
            if (h <= 0) throw Protocol.Invalid("h");
            var overlays = StringList(p, "overlays") ?? new List<string> { "base" };
            if (overlays.Count < 1 || overlays.Count > 5 || overlays.Distinct().Count() != overlays.Count ||
                overlays.Any(o => o != "base" && o != "oxygen" && o != "temperature" && o != "disease" && o != "radiation"))
                throw Protocol.Invalid("overlays");
            int limit = OptionalInt(p, "orders_limit") ?? 20;
            if (limit < 1 || limit > 1000) throw Protocol.Invalid("orders_limit");
            if ((long)w * h > 4096) throw new RpcException(-32002, "请求的区域过大");
            Bounds(x, y, w, h);
            var summary = game.Summary();
            var maps = new JArray();
            foreach (string overlay in overlays)
                maps.Add(ViewArea(x, y, new JObject { ["w"] = w, ["h"] = h, ["overlay"] = overlay }));
            return new JObject {
                ["summary"] = summary, ["maps"] = maps,
                ["orders"] = game.ListOrders(Protocol.OrderTypes, limit)
            };
        }

        private JObject BuildUtilityPath(JObject p)
        {
            string id = StringParam(p, "building");
            var raw = p["cells"] as JArray;
            if (raw == null || raw.Count < 2) throw Protocol.Invalid("cells");
            var cells = new List<GridPoint>();
            var seen = new HashSet<GridPoint>();
            foreach (var token in raw)
            {
                var pair = token as JArray;
                if (pair == null || pair.Count != 2) throw Protocol.Invalid("cells");
                int x, y;
                try { x = AreaInteger(pair[0]); y = AreaInteger(pair[1]); }
                catch (RpcException) { throw Protocol.Invalid("cells"); }
                var point = new GridPoint(x, y);
                if (!seen.Add(point) || (cells.Count != 0 &&
                    Math.Abs((long)x - cells[cells.Count - 1].X) + Math.Abs((long)y - cells[cells.Count - 1].Y) != 1))
                    throw Protocol.Invalid("cells");
                cells.Add(point);
            }
            var materials = StringList(p, "materials");
            int priority = OptionalPriority(p, 5);
            if (cells.Count > 128) throw new RpcException(-32002, "请求的区域过大");
            foreach (var point in cells) Bounds(point.X, point.Y, 1, 1);
            return game.BuildUtilityPath(id, materials, priority, cells);
        }

        private JObject AssignBuilding(JObject p)
        {
            int id = Protocol.Integer(p, "instance_id");
            if (p["duplicant_id"] == null) throw Protocol.Invalid("duplicant_id");
            int? dupeId = p["duplicant_id"].Type == JTokenType.Null ? (int?)null : Protocol.Integer(p, "duplicant_id");
            return game.AssignBuilding(id, dupeId);
        }

        private JObject WorkPriority(JObject p)
        {
            int id = Protocol.Integer(p, "duplicant_id");
            string groupId = StringParam(p, "chore_group_id");
            int priority = Protocol.Integer(p, "priority");
            if (priority < 0 || priority > 5) throw Protocol.Invalid("priority");
            return game.SetWorkPriority(id, groupId, priority);
        }

        private JObject Cleanup(JObject p)
        {
            string kind = StringParam(p, "kind");
            if (kind != "sweep" && kind != "harvest") throw Protocol.Invalid("kind");
            int id = Protocol.Integer(p, "instance_id");
            bool marked = RequiredBool(p, "marked");
            int? priority = p["priority"] == null ? (int?)null : RequiredPriority(p);
            bool? autoHarvest = null;
            if (p["auto_harvest"] != null)
            {
                if (kind != "harvest" || p["auto_harvest"].Type != JTokenType.Boolean)
                    throw Protocol.Invalid("auto_harvest");
                autoHarvest = (bool)p["auto_harvest"];
            }
            return game.SetCleanup(kind, id, marked, priority, autoHarvest);
        }

        private JObject SetPlanting(JObject p)
        {
            int id = Protocol.Integer(p, "instance_id");
            if (p["seed_id"] == null) throw Protocol.Invalid("seed_id");
            string seedId = p["seed_id"].Type == JTokenType.Null ? null : StringParam(p, "seed_id");
            bool? autoHarvest = p["auto_harvest"] == null ? (bool?)null : RequiredBool(p, "auto_harvest");
            return game.SetPlanting(id, seedId, autoHarvest);
        }

        private JObject SetBuildingControl(JObject p)
        {
            int id = Protocol.Integer(p, "instance_id");
            string kind = StringParam(p, "kind");
            switch (kind)
            {
                case "activation_range": case "threshold": case "capacity":
                case "valve": case "switch": case "slider":
                    break;
                default:
                    throw Protocol.Invalid("kind");
            }
            return game.SetBuildingControl(id, kind, p);
        }

        private JObject MoveDuplicantTo(JObject p)
        {
            int id = Protocol.Integer(p, "duplicant_id");
            int x = Protocol.Integer(p, "x");
            int y = Protocol.Integer(p, "y");
            Bounds(x, y, 1, 1);
            return game.MoveDuplicantTo(id, x, y);
        }

        private JObject CameraFocus(JObject p)
        {
            int x = Protocol.Integer(p, "x");
            int y = Protocol.Integer(p, "y");
            double? zoom = null;
            if (p["zoom"] != null)
            {
                var t = p["zoom"];
                if (t.Type != JTokenType.Integer && t.Type != JTokenType.Float) throw Protocol.Invalid("zoom");
                double z = (double)t;
                if (double.IsNaN(z) || double.IsInfinity(z) || z < 2.0 || z > 20.0) throw Protocol.Invalid("zoom");
                zoom = z;
            }
            Bounds(x, y, 1, 1);
            return game.CameraFocus(x, y, zoom);
        }

        private JObject Mop(JObject p)
        {
            var area = ValidateAreaSyntax(p);
            bool marked = OptionalBool(p, "marked", true);
            int priority = OptionalPriority(p, 5);
            return game.Mop(ResolveAreaCells(area), marked, priority);
        }
    }
}
