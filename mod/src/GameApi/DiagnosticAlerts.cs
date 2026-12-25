using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Reflection;
using Newtonsoft.Json.Linq;
using Opinion = ColonyDiagnostic.DiagnosticResult.Opinion;

namespace OniAiBridge.GameApi
{
    internal sealed class DiagnosticAlerts
    {
        private static readonly FieldInfo WorldDiagnostics = typeof(ColonyDiagnosticUtility).GetField(
            "worldDiagnostics", BindingFlags.Instance | BindingFlags.NonPublic);

        private static readonly FieldInfo Notifications = typeof(NotificationManager).GetField(
            "notifications", BindingFlags.Instance | BindingFlags.NonPublic);

        private readonly Dictionary<System.Tuple<string, string, string>, int> previousRanks =
            new Dictionary<System.Tuple<string, string, string>, int>();

        private NotificationManager sampledNotifications;

        private JArray current = new JArray();

        private WorldContainer sampledWorld;

        private ColonyDiagnosticUtility sampledUtility;

        private int sampledWorldId = -1;

        private long nextSample;

        private bool baseline;

        private bool diagnosticBaseline;

        public void Reset()
        {
            sampledWorld = null;
            sampledUtility = null;
            sampledNotifications = null;
            sampledWorldId = -1;
            previousRanks.Clear();
            current = new JArray();
            baseline = false;
            diagnosticBaseline = false;
            nextSample = 0;
        }

        public JArray Snapshot(WorldContainer world)
        {
            return sampledWorld == world && world != null && sampledWorldId == world.id
                ? (JArray)current.DeepClone() : new JArray();
        }

        public void Poll(WorldContainer world, System.Action<JObject> publish)
        {
            var utility = ColonyDiagnosticUtility.Instance;
            var manager = NotificationManager.Instance;
            if (world == null || utility == null || manager == null)
            {
                Reset();
                return;
            }
            if (sampledWorld != world || sampledWorldId != world.id || sampledUtility != utility
                || sampledNotifications != manager)
            {
                Reset();
                sampledWorld = world;
                sampledWorldId = world.id;
                sampledUtility = utility;
                sampledNotifications = manager;
            }
            long now = Stopwatch.GetTimestamp();
            if (now < nextSample)
            {
                return;
            }
            nextSample = now + Stopwatch.Frequency;
            if (WorldDiagnostics == null)
            {
                throw new MissingFieldException(typeof(ColonyDiagnosticUtility).FullName, "worldDiagnostics");
            }
            var byWorld = (Dictionary<int, List<ColonyDiagnostic>>)WorldDiagnostics.GetValue(utility);
            List<ColonyDiagnostic> diagnostics = null;
            if (byWorld != null)
            {
                byWorld.TryGetValue(world.id, out diagnostics);
            }
            // A world awaiting diagnostics must not hide global notifications.
            bool diagnosticsReady = diagnostics != null;
            var alerts = new List<JObject>();
            foreach (var diagnostic in diagnostics ?? new List<ColonyDiagnostic>())
            {
                if (diagnostic == null || string.IsNullOrEmpty(diagnostic.id))
                {
                    continue;
                }
                var result = diagnostic.LatestResult;
                string severity = Severity(result.opinion);
                if (severity == null)
                {
                    continue;
                }
                string message = GameText.Clean(result.Message);
                if (string.IsNullOrWhiteSpace(message))
                {
                    message = GameText.Clean(diagnostic.name);
                }
                var alert = new JObject
                {
                    ["source"] = "diagnostic",
                    ["count"] = 1,
                    ["kind"] = diagnostic.id,
                    ["severity"] = severity,
                    ["text"] = message
                };
                alerts.Add(alert);
            }
            // DisplaySetting.Never only hides a UI row; do not filter diagnosticDisplaySettings.
            // RUNTIME: LatestResult remains fresh for hidden rows; hide a warning and compare bridge snapshots.
            ReadNotifications(manager, alerts);
            // List.Sort need not preserve input order: ties are resolved deterministically.
            alerts.Sort(CompareAlerts);
            current = new JArray(alerts);
            var ranks = new Dictionary<System.Tuple<string, string, string>, int>();
            foreach (JObject alert in alerts)
            {
                int previous;
                var key = Identity(alert);
                int rank = Rank((string)alert["severity"]);
                ranks[key] = rank;
                previousRanks.TryGetValue(key, out previous);
                bool sourceReady = (string)alert["source"] == "notification" || diagnosticBaseline;
                if (baseline && sourceReady && rank > previous)
                {
                    var parameters = (JObject)alert.DeepClone();
                    parameters["world_id"] = world.id;
                    publish(parameters);
                }
            }
            previousRanks.Clear();
            foreach (var entry in ranks)
            {
                previousRanks[entry.Key] = entry.Value;
            }
            baseline = true;
            diagnosticBaseline = diagnosticsReady;
        }

        private static System.Tuple<string, string, string> Identity(JObject alert)
        {
            string source = (string)alert["source"];
            return System.Tuple.Create(source, (string)alert["kind"],
                source == "notification" ? (string)alert["text"] : "");
        }

        private static int CompareAlerts(JObject left, JObject right)
        {
            int comparison = Rank((string)right["severity"]).CompareTo(Rank((string)left["severity"]));
            if (comparison != 0)
            {
                return comparison;
            }
            comparison = string.CompareOrdinal((string)left["source"], (string)right["source"]);
            if (comparison != 0)
            {
                return comparison;
            }
            comparison = string.CompareOrdinal((string)left["kind"], (string)right["kind"]);
            return comparison != 0 ? comparison : string.CompareOrdinal((string)left["text"], (string)right["text"]);
        }

        private static void ReadNotifications(NotificationManager manager, List<JObject> alerts)
        {
            if (Notifications == null)
            {
                throw new MissingFieldException(typeof(NotificationManager).FullName, "notifications");
            }
            var notifications = (List<Notification>)Notifications.GetValue(manager);
            if (notifications == null)
            {
                throw new InvalidOperationException("NotificationManager.notifications 尚未就绪");
            }
            var grouped = new Dictionary<System.Tuple<string, string>, JObject>();
            // RUNTIME: current-list and IsReady/Delay semantics; compare delayed notices in the UI.
            // Never read pendingNotifications or change notification state.
            foreach (var notification in notifications)
            {
                if (notification == null || !notification.IsReady())
                {
                    continue;
                }
                string severity;
                switch (notification.Type)
                {
                    case NotificationType.DuplicantThreatening:
                        severity = "critical";
                        break;
                    case NotificationType.Bad:
                        severity = "warning";
                        break;
                    case NotificationType.BadMinor:
                    case NotificationType.Tutorial:
                        severity = "info";
                        break;
                    default:
                        continue;
                }
                string kind = "Notification:" + notification.Type;
                string message = GameText.Clean(notification.titleText);
                var key = System.Tuple.Create(kind, message);
                JObject alert;
                if (grouped.TryGetValue(key, out alert))
                {
                    alert["count"] = (int)alert["count"] + 1;
                }
                else
                {
                    alert = new JObject
                    {
                        ["source"] = "notification",
                        ["count"] = 1,
                        ["kind"] = kind,
                        ["severity"] = severity,
                        ["text"] = message
                    };
                    grouped.Add(key, alert);
                    alerts.Add(alert);
                }
            }
        }

        private static int Rank(string severity)
        {
            return severity == "critical" ? 3 : severity == "warning" ? 2 : 1;
        }

        private static string Severity(Opinion opinion)
        {
            switch (opinion)
            {
                case Opinion.DuplicantThreatening:
                case Opinion.Bad:
                    return "critical";
                case Opinion.Warning:
                    return "warning";
                case Opinion.Concern:
                case Opinion.Suggestion:
                    return "info";
                default:
                    return null;
            }
        }
    }
}
