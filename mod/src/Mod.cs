using System;
using OniAiBridge.GameApi;
using OniAiBridge.Handlers;
using OniAiBridge.Net;

namespace OniAiBridge
{
    // Game-dependent entry declarations live in GameApi/ModEntry.cs.
    public partial class Mod
    {
        internal static BridgeServer Server;

        internal static MainThreadDispatcher Dispatcher;

        internal static OniGameApi Api;

        internal static void StartBridge(System.Action<string> logInfo, System.Action<Exception> logError)
        {
            if (Server != null)
            {
                return;
            }
            Dispatcher = new MainThreadDispatcher();
            Api = new OniGameApi();
            Server = new BridgeServer(Dispatcher, new RequestHandlers(Api, Dispatcher), logInfo, logError);
            Api.Event += Server.Publish;
            if (!Server.Start())
            {
                Api.Event -= Server.Publish;
                Server.Dispose();
                Server = null;
            }
        }

        internal static void StopBridge()
        {
            if (Server != null)
            {
                Server.Dispose();
            }
            Server = null;
        }
    }
}
