using System;
using System.Collections.Concurrent;
using HarmonyLib;
using UnityEngine;

namespace OniAiBridge
{
    public partial class Mod : KMod.UserMod2
    {
        public override void OnLoad(Harmony harmony)
        {
            base.OnLoad(harmony);
            StartBridge(GameApi.BridgeHost.QueueInfo, GameApi.BridgeHost.QueueError);
            // Host creation is deferred until Unity's first UI frame.
            harmony.PatchAll(typeof(Mod).Assembly);
        }
    }
}

namespace OniAiBridge.GameApi
{
    // Global.Update is private; Harmony resolves and patches it once during OnLoad.
    [HarmonyPatch(typeof(Global), "Update")]
    internal static class HostBootstrap
    {
        private static bool created;

        private static void Postfix()
        {
            if (created)
            {
                return;
            }
            created = true;
            var host = new GameObject("OniAiBridge dispatcher");
            UnityEngine.Object.DontDestroyOnLoad(host);
            host.AddComponent<BridgeHost>();
            BridgeHost.QueueInfo("[OniAiBridge] 主线程宿主对象已创建");
        }
    }

    public sealed class BridgeHost : MonoBehaviour
    {
        private sealed class LogEntry
        {
            public string Message;

            public Exception Error;
        }

        private static readonly ConcurrentQueue<LogEntry> logs = new ConcurrentQueue<LogEntry>();

        private bool failed;

        public static void QueueError(Exception error)
        {
            // Safe on network threads; Unity logging is deferred to Update.
            logs.Enqueue(new LogEntry { Error = error });
        }

        public static void QueueInfo(string message)
        {
            logs.Enqueue(new LogEntry { Message = message });
        }

        private void Update()
        {
            LogEntry queued;
            while (logs.TryDequeue(out queued))
            {
                if (queued.Error != null)
                {
                    Debug.LogWarning("[OniAiBridge] " + queued.Error);
                }
                else
                {
                    Debug.Log(queued.Message);
                }
            }
            try
            {
                Mod.Api.Poll();
                failed = false;
            }
            catch (Exception error)
            {
                if (!failed)
                {
                    Debug.LogWarning("[OniAiBridge] " + error);
                }
                failed = true;
            }
            Mod.Dispatcher.Pump();
        }

        private void OnApplicationQuit()
        {
            Mod.StopBridge();
        }
    }
}
