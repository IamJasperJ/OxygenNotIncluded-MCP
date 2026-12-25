using System;
using Newtonsoft.Json.Linq;

namespace OniAiBridge.Net
{
    public static class Protocol
    {
        public const int Version = 0;

        public const int Port = 8765;

        public const int MaxLineBytes = 1024 * 1024;

        public static readonly string[] Events =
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

        public static readonly string[] OrderTypes =
        {
            "dig",
            "build",
            "deconstruct"
        };

        public static RpcException Invalid(string field)
        {
            return new RpcException(-32602, "参数非法", new JObject { ["field"] = field });
        }

        public static int Integer(JObject p, string field)
        {
            var value = p[field];
            if (value == null || value.Type != JTokenType.Integer)
            {
                throw Invalid(field);
            }
            try
            {
                return checked((int)value);
            }
            catch (OverflowException)
            {
                throw Invalid(field);
            }
        }
    }

    public sealed class RpcException : Exception
    {
        public readonly int Code;

        public readonly JToken DataValue;

        public RpcException(int code, string message, JToken data = null) : base(message)
        {
            Code = code;
            DataValue = data;
        }
    }
}
