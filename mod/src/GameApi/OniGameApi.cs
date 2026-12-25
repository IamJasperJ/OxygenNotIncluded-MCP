using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Linq;
using Newtonsoft.Json.Linq;
using UnityEngine;

namespace OniAiBridge.GameApi
{
    public sealed partial class OniGameApi : IGameApi
    {
        private struct CellPosition
        {
            public int X;

            public int Y;
        }

        public bool InGame
        {
            get
            {
                if (Game.Instance == null || GameClock.Instance == null || SpeedControlScreen.Instance == null
                    || SaveGame.Instance == null || Research.Instance == null || ClusterManager.Instance == null
                    || ColonyDiagnosticUtility.Instance == null || NotificationManager.Instance == null
                    || Grid.WidthInCells <= 0 || Grid.HeightInCells <= 0
                    || Grid.WorldIdx == null || Grid.Element == null || Grid.Visible == null)
                {
                    return false;
                }
                // RUNTIME: ClusterManager/activeWorld also exist in base game; test without DLC and during loading.
                var world = ClusterManager.Instance.activeWorld;
                if (world == null)
                {
                    return false;
                }
                var offset = world.WorldOffset;
                var size = world.WorldSize;
                return size.x > 0 && size.y > 0 && offset.x >= 0 && offset.y >= 0
                    && (long)offset.x + size.x <= Width && (long)offset.y + size.y <= Height;
            }
        }

        public int Width
        {
            get { return Grid.WidthInCells; }
        }

        public int Height
        {
            get { return Grid.HeightInCells; }
        }

        public string[] SupportedEvents
        {
            get
            {
                return new[]
                {
                    "event.cycle_started",
                    "event.alert",
                    "event.pause_changed",
                    "event.game_loaded",
                    "event.game_unloaded",
                    "event.orders_drained",
                    "event.world_changed",
                    "event.research_changed",
                    "event.printing_ready"
                };
            }
        }

        public int GameBuild
        {
            get { return checked((int)KleiVersion.ChangeList); }
        }

        private int Cycle
        {
            get
            {
                return GameClock.Instance.GetCycle() + 1; // RUNTIME: zero-based; compare with the UI cycle number.
            }
        }

        private double TimeInCycle
        {
            get
            {
                return GameClock.Instance.GetTimeSinceStartOfCycle();
            }
        }

        private static double Percentage(GameObject obj, Klei.AI.Amount definition)
        {
            var amount = definition.Lookup(obj);
            double maximum = amount.GetMax(); // RUNTIME: value/max gives percent; compare dupe status panels.
            return maximum <= 0 ? 0 : Math.Max(0, Math.Min(100, amount.value * 100.0 / maximum));
        }

        private static int CellOf(GameObject obj)
        {
            return Grid.PosToCell(obj); // RUNTIME: anchor is the protocol cell; compare dupe/pod map positions.
        }

        private static CellPosition Position(GameObject obj)
        {
            return Position(CellOf(obj));
        }

        private static CellPosition Position(int cell)
        {
            int x;
            int y;
            Grid.CellToXY(cell, out x, out y);
            return new CellPosition { X = x, Y = y };
        }

        private static int DuplicantId(MinionIdentity identity)
        {
            var prefab = identity.GetComponent<KPrefabID>();
            // RUNTIME: Assume KPrefabID.InstanceID is serialized and preserved across save/load;
            // signature exports expose ISaveLoadable/OnDeserializedMethod but omit serialization attributes.
            // verify by saving and reloading a colony and checking duplicants[].id and inspect.duplicants.
            if (prefab == null)
            {
                throw new InvalidOperationException("MinionIdentity is missing KPrefabID; no persistent duplicant ID available");
            }
            return prefab.InstanceID;
        }

        public JObject TimeState()
        {
            return new JObject
            {
                ["paused"] = SpeedControlScreen.Instance.IsPaused,
                ["speed"] = SpeedControlScreen.Instance.GetSpeed() + 1
            };
        }

        public JObject SetPaused(bool paused)
        {
            var control = SpeedControlScreen.Instance;
            if (control.IsPaused != paused)
            {
                if (paused)
                {
                    control.Pause(playSound: false, isCrashed: false);
                }
                else
                {
                    control.Unpause(playSound: false);
                }
            }
            EmitTimeChange();
            return TimeState();
        }

        public JObject SetSpeed(int speed)
        {
            var control = SpeedControlScreen.Instance;
            bool paused = control.IsPaused;
            control.SetSpeed(speed - 1);
            if (control.IsPaused != paused)
            {
                if (paused)
                {
                    control.Pause(playSound: false, isCrashed: false);
                }
                else
                {
                    control.Unpause(playSound: false);
                }
            }
            EmitTimeChange();
            return TimeState();
        }
    }
}
