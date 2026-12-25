using System;
using System.Linq;
using Newtonsoft.Json.Linq;

namespace OniAiBridge.GameApi
{
    public sealed partial class OniGameApi
    {
        private static Tech TechFor(string id)
        {
            var tech = Db.Get().Techs.resources.FirstOrDefault(t => t.Id == id);
            if (tech == null) throw UnknownEntity("tech_id", new JValue(id));
            return tech;
        }

        private static JObject ResearchQueue()
        {
            var research = Research.Instance;
            var active = research.GetActiveResearch();
            var target = research.GetTargetResearch();
            var queue = research.GetResearchQueue();
            return new JObject {
                ["active"] = active == null ? null : active.tech.Id,
                ["target"] = target == null ? null : target.tech.Id,
                ["queue"] = queue == null ? new JArray() : new JArray(queue.Where(t => t != null && t.tech != null).Select(t => t.tech.Id))
            };
        }

        private static bool ResearchAvailable(Tech tech)
        {
            return !tech.Disabled && !tech.IsComplete() && tech.ArePrerequisitesComplete();
        }

        private static JObject TechRow(Tech tech)
        {
            var instance = Research.Instance.GetTechInstance(tech.Id);
            // RUNTIME: GetTechInstance is a read-only lookup; percentage is a fraction.
            double progress = tech.IsComplete() ? 100 : instance == null ? 0 :
                Math.Max(0, Math.Min(100, instance.GetTotalPercentageComplete() * 100.0));
            var costs = new JObject();
            if (tech.costsByResearchTypeID != null)
                foreach (var pair in tech.costsByResearchTypeID) costs[pair.Key] = pair.Value;
            return new JObject {
                ["id"] = tech.Id, ["name"] = GameText.Clean(tech.Name), ["description"] = GameText.Clean(tech.desc),
                ["completed"] = tech.IsComplete(), ["available"] = ResearchAvailable(tech), ["progress_pct"] = progress,
                ["prerequisites"] = tech.requiredTech == null ? new JArray() : new JArray(tech.requiredTech.Select(t => t.Id)),
                ["unlocks"] = tech.unlockedItemIDs == null ? new JArray() : new JArray(tech.unlockedItemIDs), ["costs"] = costs
            };
        }

        public JObject ResearchList(string query, bool onlyAvailable, PageRequest page)
        {
            var techs = Db.Get().Techs.resources.Where(t => Matches(query, t.Id, GameText.Clean(t.Name))
                && (!onlyAvailable || ResearchAvailable(t))).OrderBy(t => t.Id, StringComparer.Ordinal).ToList();
            var result = ResearchQueue();
            result["total"] = techs.Count;
            result["offset"] = page.Offset;
            result["truncated"] = (long)page.Offset + page.Limit < techs.Count;
            result["items"] = new JArray(techs.Skip(page.Offset).Take(page.Limit).Select(TechRow));
            return result;
        }

        public JObject SelectResearch(string id, bool clearQueue)
        {
            var tech = TechFor(id);
            if (tech.Disabled || tech.IsComplete()) throw Unavailable("research_unavailable");
            // RUNTIME: SetActiveResearch queues prerequisites and clearQueue clears existing targets; compare research UI.
            Research.Instance.SetActiveResearch(tech, clearQueue);
            return ResearchQueue();
        }

        public JObject CancelResearch(string id)
        {
            var tech = TechFor(id);
            if (Research.Instance.GetResearchQueue().Any(t => t != null && t.tech.Id == id))
                Research.Instance.CancelResearch(tech);
            return ResearchQueue();
        }
    }
}
