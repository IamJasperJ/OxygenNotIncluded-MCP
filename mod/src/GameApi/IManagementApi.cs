using System.Collections.Generic;
using Newtonsoft.Json.Linq;

namespace OniAiBridge.GameApi
{
    public struct PageRequest
    {
        public int Limit;
        public int Offset;
    }

    public interface IManagementApi
    {
        JObject Worlds();
        JObject SelectWorld(int worldId);
        JObject InspectMany(IList<GridPoint> cells);
        JObject Resources(int? worldId, string query, IList<string> tags, PageRequest page);
        JObject Buildings(int? worldId, string query, PageRequest page);
        JObject InspectBuilding(int id);
        JObject SetBuildingPriority(int id, int priority);
        JObject SetStoragePolicy(int id, int storageIndex, bool onlyFetchMarked);
        JObject AssignBuilding(int id, int? duplicantId);
        JObject SetBuildingEnabled(int id, bool enabled);
        JObject SetRecipeQueue(int id, string recipeId, int count);
        JObject SetStorageFilter(int id, IList<string> tags);
        JObject SetElementFilter(int id, string tag);
        JObject SetPlanting(int id, string seedId, bool? autoHarvest);
        JObject SetBuildingControl(int id, string kind, JObject parameters);
        JObject ResearchList(string query, bool onlyAvailable, PageRequest page);
        JObject SelectResearch(string id, bool clearQueue);
        JObject CancelResearch(string id);
        JObject Duplicants(int? worldId, PageRequest page);
        JObject InspectDuplicant(int id, bool includeInternalAttributes = false);
        JObject DuplicantReachability(int id, IList<GridPoint> cells);
        JObject SetWorkPriority(int id, string groupId, int priority);
        JObject LearnSkill(int id, string skillId);
        JObject SetFoodPermission(int id, string foodId, bool allowed);
        JObject MoveDuplicantTo(int id, int x, int y);
        JObject Rooms(int? worldId, PageRequest page);
        JObject Power(int? worldId, PageRequest page);
        JObject PowerCircuits(int? worldId);
        JObject Utilities(IList<GridPoint> cells);
        JObject BuildUtilityPath(string id, IList<string> materials, int priority, IList<GridPoint> cells);
        JObject CleanupList(int? worldId, PageRequest page);
        JObject SetCleanup(string kind, int id, bool marked, int? priority, bool? autoHarvest = null);
        JObject Mop(IList<GridPoint> cells, bool marked, int priority);
        JObject InspectMop(IList<GridPoint> cells);
        JObject Schedules();
        JObject AssignSchedule(int index, string expectedName, int duplicantId);
        JObject DuplicateSchedule(int index, string expectedName, string name);
        JObject SetScheduleBlocks(int index, string expectedName, IList<string> blocks);
        JObject PrintingStatus();
        JObject OpenPrinting();
        JObject ChooseDuplicant(string optionId);
        JObject ChooseCarePackage(string optionId);
        JObject RejectPrinting();
        JObject CameraFocus(int x, int y, double? zoom);
    }
}
