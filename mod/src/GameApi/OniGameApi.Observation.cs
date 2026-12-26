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
        private WorldContainer oxygenWorld;

        private int oxygenWorldId = -1;

        private int oxygenX;

        private int oxygenY;

        private int oxygenWidth;

        private int oxygenHeight;

        private long oxygenSampledAt;

        private double oxygenPercentage;

        private long caloriesSampledAt;

        private double cachedCaloriesKcal;

        private JObject Duplicant(MinionIdentity identity)
        {
            var obj = identity.gameObject;
            var pos = Position(obj);
            var amounts = Db.Get().Amounts;
            double stress = Percentage(obj, amounts.Stress);
            double calories = amounts.Calories.Lookup(obj).value / 1000.0;
            double breath = Percentage(obj, amounts.Breath);
            double health = Percentage(obj, amounts.HitPoints);
            var driver = identity.GetComponent<ChoreDriver>();
            var chore = driver == null ? null : driver.GetCurrentChore();
            string choreId = chore == null ? null : chore.choreType.Id;
            var flags = new JArray();
            if (chore == null || chore is IdleChore || chore.choreType == Db.Get().ChoreTypes.Idle)
            {
                flags.Add("idle");
            }
            if (breath < 50)
            {
                flags.Add("suffocating");
            }
            if (calories < 1000)
            {
                flags.Add("starving");
            }
            if (stress >= 60)
            {
                flags.Add("stressed");
            }
            if (health <= 0)
            {
                flags.Add("incapacitated");
            }
            return new JObject
            {
                ["id"] = DuplicantId(identity),
                ["name"] = GameText.Clean(identity.GetProperName()),
                ["x"] = pos.X,
                ["y"] = pos.Y,
                ["current_chore"] = choreId == null ? JValue.CreateNull() : new JValue(choreId),
                ["stress"] = stress,
                ["calories"] = calories,
                ["breath"] = breath,
                ["health"] = health,
                ["flags"] = flags
            };
        }

        private static bool IsBreathable(SimHashes element)
        {
            return element == SimHashes.Oxygen || element == SimHashes.ContaminatedOxygen;
        }

        public JObject Summary()
        {
            var world = ClusterManager.Instance.activeWorld;
            var offset = world.WorldOffset;
            var size = world.WorldSize;
            var duplicants = new JArray();
            foreach (var identity in Components.LiveMinionIdentities.Items)
            {
                duplicants.Add(Duplicant(identity));
            }
            double calories = TotalFoodCaloriesKcal();
            JObject pod = null;
            var pods = Components.Telepads.Items;
            foreach (var candidate in pods)
            {
                int cell = CellOf(candidate.gameObject);
                // RUNTIME: pod membership across asteroid switches; test worlds with and without a pod.
                if (!Grid.IsValidCell(cell) || Grid.WorldIdx[cell] != world.id)
                {
                    continue;
                }
                var position = Position(cell);
                pod = new JObject { ["x"] = position.X, ["y"] = position.Y };
                break;
            }
            var time = TimeState();
            return new JObject
            {
                ["colony_name"] = GameText.Clean(SaveGame.Instance.BaseName),
                ["cycle"] = Cycle,
                ["time_in_cycle"] = TimeInCycle,
                ["paused"] = time["paused"],
                ["speed"] = time["speed"],
                ["world"] = new JObject { ["width"] = Width, ["height"] = Height },
                ["active_world"] = new JObject
                {
                    ["id"] = world.id,
                    ["x"] = offset.x,
                    ["y"] = offset.y,
                    ["w"] = size.x,
                    ["h"] = size.y
                },
                ["printing_pod"] = pod,
                ["duplicants"] = duplicants,
                ["resources"] = new JObject
                {
                    ["calories_kcal"] = calories,
                    ["oxygen_breathable_pct"] = OxygenPercentage(world)
                },
                ["alerts"] = alerts.Snapshot(world),
                ["research"] = ResearchState()
            };
        }

        private double TotalFoodCaloriesKcal()
        {
            long now = Stopwatch.GetTimestamp();
            if (caloriesSampledAt != 0 && now - caloriesSampledAt < 2 * Stopwatch.Frequency)
            {
                return cachedCaloriesKcal;
            }
            double calories = 0;
            foreach (var edible in Components.Edibles.Items)
            {
                if (edible != null) calories += edible.Calories / 1000.0;
            }
            cachedCaloriesKcal = calories;
            caloriesSampledAt = now;
            return calories;
        }

        private double OxygenPercentage(WorldContainer world)
        {
            var offset = world.WorldOffset;
            var size = world.WorldSize;
            long now = Stopwatch.GetTimestamp();
            if (oxygenWorld == world && oxygenWorldId == world.id
                && oxygenX == offset.x && oxygenY == offset.y
                && oxygenWidth == size.x && oxygenHeight == size.y
                && now - oxygenSampledAt < 5 * Stopwatch.Frequency)
            {
                return oxygenPercentage;
            }
            int explored = 0;
            int breathable = 0;
            for (int y = offset.y; y < offset.y + size.y; y++)
            {
                int start = Grid.XYToCell(offset.x, y);
                for (int dx = 0; dx < size.x; dx++)
                {
                    int cell = start + dx;
                    if (!IsExplored(cell) || Grid.Solid[cell])
                    {
                        continue;
                    }
                    explored++;
                    if (IsBreathable(Grid.Element[cell].id) && Grid.Mass[cell] >= 0.05f)
                    {
                        breathable++;
                    }
                }
            }
            oxygenWorld = world;
            oxygenWorldId = world.id;
            oxygenX = offset.x;
            oxygenY = offset.y;
            oxygenWidth = size.x;
            oxygenHeight = size.y;
            oxygenPercentage = explored == 0 ? 0 : 100.0 * breathable / explored;
            oxygenSampledAt = Stopwatch.GetTimestamp();
            return oxygenPercentage;
        }

        private static JObject ResearchState()
        {
            var active = Research.Instance.GetActiveResearch();
            double progress = active == null ? 0
                : active.GetTotalPercentageComplete() * 100.0; // RUNTIME: fraction 0..1; compare research UI percent.
            return new JObject
            {
                ["active"] = active == null ? JValue.CreateNull() : new JValue(active.tech.Id),
                ["progress_pct"] = progress
            };
        }
    }
}
