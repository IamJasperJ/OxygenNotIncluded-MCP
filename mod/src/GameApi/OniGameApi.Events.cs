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
        private WorldContainer ordersWorld;

        private int ordersWorldId = -1;

        private long nextOrdersSample;

        private bool ordersBaseline;

        private int lastOrdersCount;

        public event System.Action<string, JObject> Event;

        private bool wasLoaded;

        private int lastCycle;
        private int lastActiveWorldId;
        private JObject lastResearchQueue;
        private bool lastPrintingReady;
        private long nextManagementSample;

        private bool lastPaused;

        private int lastSpeed;

        private readonly DiagnosticAlerts alerts = new DiagnosticAlerts();

        private void ResetOrdersTracking()
        {
            ordersWorld = null;
            ordersWorldId = -1;
            nextOrdersSample = 0;
            ordersBaseline = false;
            lastOrdersCount = 0;
        }

        private void PollOrders(WorldContainer world)
        {
            if (world == null)
            {
                ResetOrdersTracking();
                return;
            }
            if (ordersWorld != world || ordersWorldId != world.id)
            {
                ResetOrdersTracking();
                ordersWorld = world;
                ordersWorldId = world.id;
            }
            long now = Stopwatch.GetTimestamp();
            if (now < nextOrdersSample)
            {
                return;
            }
            nextOrdersSample = now + Stopwatch.Frequency;
            int count = CountWorldOrders(world.id);
            if (ordersBaseline && lastOrdersCount > 0 && count == 0)
            {
                Emit("event.orders_drained", new JObject { ["world_id"] = world.id });
            }
            lastOrdersCount = count;
            ordersBaseline = true;
        }

        private void Emit(string name, JObject parameters)
        {
            if (name != "event.game_unloaded")
            {
                parameters["cycle"] = Cycle;
                parameters["time_in_cycle"] = TimeInCycle;
            }
            var handler = Event;
            if (handler != null)
            {
                handler(name, parameters);
            }
        }

        private void EmitTimeChange()
        {
            var time = TimeState();
            bool paused = (bool)time["paused"];
            int speed = (int)time["speed"];
            if (wasLoaded && (lastPaused != paused || lastSpeed != speed))
            {
                Emit("event.pause_changed", time);
            }
            lastPaused = paused;
            lastSpeed = speed;
        }

        private void PollManagement(int worldId)
        {
            TrackPrintingScreen();
            if (lastActiveWorldId != worldId)
            {
                Emit("event.world_changed", new JObject {
                    ["previous_world_id"] = lastActiveWorldId, ["world_id"] = worldId
                });
                lastActiveWorldId = worldId;
            }
            long now = Stopwatch.GetTimestamp();
            if (now < nextManagementSample) return;
            nextManagementSample = now + Stopwatch.Frequency;
            var current = ResearchQueue();
            if (!JToken.DeepEquals(lastResearchQueue, current))
            {
                string previous = lastResearchQueue == null ? null : (string)lastResearchQueue["active"];
                var tech = previous == null ? null : Db.Get().Techs.resources.FirstOrDefault(t => t.Id == previous);
                var notification = (JObject)current.DeepClone();
                notification["completed_id"] = tech != null && tech.IsComplete() ? previous : null;
                Emit("event.research_changed", notification);
            }
            lastResearchQueue = current;
            bool ready = Immigration.Instance != null && Immigration.Instance.ImmigrantsAvailable;
            if (ready && !lastPrintingReady) Emit("event.printing_ready", new JObject());
            lastPrintingReady = ready;
        }

        public void Poll()
        {
            bool loaded = InGame;
            if (!loaded)
            {
                if (wasLoaded)
                {
                    wasLoaded = false;
                    alerts.Reset();
                    ResetOrdersTracking();
                    cancelledDiggables.Clear();
                    oxygenWorld = null;
                    caloriesSampledAt = 0;
                    ResetPrintingOffers(null);
                    Emit("event.game_unloaded", new JObject());
                }
                return;
            }
            if (!wasLoaded)
            {
                oxygenWorld = null;
                caloriesSampledAt = 0;
                ResetOrdersTracking();
                cancelledDiggables.Clear();
                lastCycle = Cycle;
                lastActiveWorldId = ClusterManager.Instance.activeWorldId;
                lastResearchQueue = ResearchQueue();
                lastPrintingReady = Immigration.Instance != null && Immigration.Instance.ImmigrantsAvailable;
                nextManagementSample = 0;
                var state = TimeState();
                lastPaused = (bool)state["paused"];
                lastSpeed = (int)state["speed"];
                var name = GameText.Clean(SaveGame.Instance.BaseName);
                wasLoaded = true;
                Emit("event.game_loaded", new JObject { ["colony_name"] = name });
            }
            if (Cycle != lastCycle)
            {
                lastCycle = Cycle;
                Emit("event.cycle_started", new JObject());
            }
            EmitTimeChange();
            var world = ClusterManager.Instance.activeWorld;
            if (oxygenWorld != world || oxygenWorldId != world.id)
            {
                oxygenWorld = null;
            }
            alerts.Poll(world, alert => Emit("event.alert", alert));
            PollOrders(world);
            PollManagement(world.id);
        }
    }
}
