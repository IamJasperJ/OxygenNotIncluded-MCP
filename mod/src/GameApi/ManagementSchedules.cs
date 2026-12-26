using System.Collections.Generic;
using System.Linq;
using Newtonsoft.Json.Linq;
using OniAiBridge.Net;

namespace OniAiBridge.GameApi
{
    public sealed partial class OniGameApi
    {
        public JObject Schedules()
        {
            var schedules = new JArray();
            var manager = ScheduleManager.Instance;
            if (manager != null)
            {
                var list = manager.GetSchedules();
                for (int i = 0; i < list.Count; i++)
                {
                    var schedule = list[i];
                    var assigned = Components.LiveMinionIdentities.Items
                        .Where(d => d != null && d.GetComponent<Schedulable>() != null &&
                            schedule.IsAssigned(d.GetComponent<Schedulable>()))
                        .Select(DuplicantId).OrderBy(id => id);
                    schedules.Add(new JObject { ["index"] = i, ["name"] = GameText.Clean(schedule.name),
                        ["blocks"] = new JArray(schedule.GetBlocks().Select(b => b.GroupId)),
                        ["current_block"] = schedule.GetCurrentBlockIdx(), ["duplicant_ids"] = new JArray(assigned) });
                }
            }
            return new JObject { ["schedules"] = schedules };
        }

        private static Schedule ScheduleFor(int index, string expectedName)
        {
            var manager = ScheduleManager.Instance;
            var list = manager == null ? null : manager.GetSchedules();
            if (list == null || index < 0 || index >= list.Count)
                throw UnknownEntity("schedule_index", new JValue(index));
            if (GameText.Clean(list[index].name) != expectedName) throw Unavailable("schedule_changed");
            return list[index];
        }

        public JObject AssignSchedule(int index, string expectedName, int duplicantId)
        {
            var dupe = DuplicantFor(duplicantId);
            var schedule = ScheduleFor(index, expectedName);
            var schedulable = dupe.GetComponent<Schedulable>();
            if (schedulable == null) throw Unavailable("schedule_unavailable");
            // Schedule.Assign does not remove the duplicant from prior schedules; unassign all others first.
            var manager = ScheduleManager.Instance;
            if (manager != null)
            {
                foreach (var other in manager.GetSchedules())
                {
                    if (other != null && other != schedule && other.IsAssigned(schedulable))
                    {
                        other.Unassign(schedulable);
                    }
                }
            }
            if (!schedule.IsAssigned(schedulable))
            {
                schedule.Assign(schedulable);
            }
            return new JObject { ["schedule_index"] = ScheduleManager.Instance.GetSchedules().IndexOf(schedulable.GetSchedule()),
                ["duplicant_id"] = duplicantId };
        }

        public JObject DuplicateSchedule(int index, string expectedName, string name)
        {
            var source = ScheduleFor(index, expectedName);
            var copy = ScheduleManager.Instance.DuplicateSchedule(source);
            if (copy == null) throw Unavailable("schedule_unavailable");
            if (name != null) copy.name = name;
            return new JObject { ["schedule_index"] = ScheduleManager.Instance.GetSchedules().IndexOf(copy),
                ["name"] = GameText.Clean(copy.name) };
        }

        public JObject SetScheduleBlocks(int index, string expectedName, IList<string> blocks)
        {
            var schedule = ScheduleFor(index, expectedName);
            var existing = schedule.GetBlocks();
            if (blocks == null || existing == null || blocks.Count != existing.Count)
                throw Protocol.Invalid("blocks");
            var groups = new List<ScheduleGroup>(blocks.Count);
            var dbGroups = Db.Get().ScheduleGroups;
            foreach (string groupId in blocks)
            {
                var group = dbGroups.TryGet(groupId);
                if (group == null) throw Protocol.Invalid("blocks");
                groups.Add(group);
            }
            for (int i = 0; i < groups.Count; i++)
            {
                schedule.SetBlockGroup(i, groups[i]);
            }
            return new JObject {
                ["schedule_index"] = index,
                ["name"] = GameText.Clean(schedule.name),
                ["blocks"] = new JArray(schedule.GetBlocks().Select(b => b.GroupId))
            };
        }
    }
}
