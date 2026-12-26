using System;
using System.Collections.Generic;
using System.Linq;
using Newtonsoft.Json.Linq;
using OniAiBridge.GameApi;
using OniAiBridge.Net;

namespace OniAiBridge.Handlers
{
    public sealed partial class RequestHandlers
    {
        private struct ParsedArea
        {
            public bool IsRect;

            public int X;

            public int Y;

            public int W;

            public int H;

            public List<GridPoint> Cells;
        }

        private readonly IGameApi game;

        private readonly MainThreadDispatcher dispatcher;

        private static readonly Dictionary<char, string> Legend = new Dictionary<char, string>
        {
            {'?', "未探索"},
            {'@', "复制人"},
            {'P', "打印舱"},
            {'B', "其他建筑"},
            {'=', "人造砖块"},
            {'H', "梯子"},
            {'+', "待建造"},
            {'x', "已标记挖掘"},
            {'#', "天然固体"},
            {'~', "液体"},
            {'.', "可呼吸格子"},
            {',', "不可呼吸的气体格子"},
            {' ', "真空"}
        };

        private sealed class Route
        {
            public readonly Func<JObject, JObject> Handle;
            public readonly bool RequiresGame;

            public Route(Func<JObject, JObject> handler, bool requiresGame)
            {
                Handle = handler;
                RequiresGame = requiresGame;
            }
        }

        private readonly Dictionary<string, Route> routes = new Dictionary<string, Route>(StringComparer.Ordinal);
        private readonly List<string> capabilities = new List<string>();

        public RequestHandlers(IGameApi game, MainThreadDispatcher dispatcher = null)
        {
            this.game = game;
            this.dispatcher = dispatcher;
            Register("bridge.hello", Hello, requiresGame: false);
            Register("bridge.stats", Stats, requiresGame: false);
            Register("game.get_summary", p => game.Summary());
            Register("time.pause", p => game.SetPaused(true));
            Register("time.resume", p => game.SetPaused(false));
            Register("time.set_speed", SetSpeed);
            Register("world.view_area", p => ViewArea(Protocol.Integer(p, "x"), Protocol.Integer(p, "y"), p));
            Register("world.inspect", Inspect);
            Register("events.subscribe", Subscribe, requiresGame: false);
            Register("orders.dig", Dig);
            Register("orders.cancel", Cancel);
            Register("orders.set_priority", SetPriority);
            Register("orders.list", ListOrders);
            Register("orders.deconstruct", Deconstruct);
            Register("orders.build", Build);
            Register("orders.preview_many", PreviewMany);
            Register("db.list_buildings", p => game.ListBuildings(
                OptionalBool(p, "only_available", true), StringParam(p, "query", "")));
            Register("db.get_building", p => game.GetBuilding(StringParam(p, "id")));
            RegisterManagementRoutes();
        }

        private void Register(string method, Func<JObject, JObject> handler, bool requiresGame = true)
        {
            routes.Add(method, new Route(handler, requiresGame));
            capabilities.Add(method);
        }

        public JObject Handle(string method, JToken parameters)
        {
            // Preserve protocol error precedence: method, game state, then parameter validation.
            Route route;
            if (method == null || !routes.TryGetValue(method, out route))
            {
                throw new RpcException(-32601, "方法不存在");
            }
            if (route.RequiresGame && !game.InGame)
            {
                throw new RpcException(-32000, "当前没有载入存档");
            }
            var p = parameters as JObject;
            if (p == null)
            {
                throw Protocol.Invalid("params");
            }
            return route.Handle(p);
        }

        private JObject SetSpeed(JObject p)
        {
            int speed = Protocol.Integer(p, "speed");
            if (speed < 1 || speed > 3)
            {
                throw Protocol.Invalid("speed");
            }
            return game.SetSpeed(speed);
        }

        private JObject Dig(JObject p)
        {
            var area = ValidateAreaSyntax(p);
            int priority = OptionalPriority(p, 5);
            var cells = ResolveAreaCells(area);
            return game.Dig(cells, priority);
        }

        private JObject Cancel(JObject p)
        {
            var area = ValidateAreaSyntax(p);
            var types = OptionalOrderTypes(p);
            var cells = ResolveAreaCells(area);
            return game.CancelOrders(cells, types);
        }

        private JObject SetPriority(JObject p)
        {
            var area = ValidateAreaSyntax(p);
            int priority = RequiredPriority(p);
            var cells = ResolveAreaCells(area);
            return game.SetPriority(cells, priority);
        }

        private JObject Deconstruct(JObject p)
        {
            var area = ValidateAreaSyntax(p);
            bool includeUtilities = OptionalBool(p, "include_utilities", false);
            return game.Deconstruct(ResolveAreaCells(area), includeUtilities);
        }

        private JObject ListOrders(JObject p)
        {
            var types = OptionalOrderTypes(p);
            int limit = OptionalLimit(p, 200);
            return game.ListOrders(types, limit);
        }

        private JObject Inspect(JObject p)
        {
            int x = Protocol.Integer(p, "x");
            int y = Protocol.Integer(p, "y");
            Bounds(x, y, 1, 1);
            return game.Inspect(x, y);
        }

        private static string StringParam(JObject p, string key, string fallback = null)
        {
            var token = p[key];
            if (token == null && fallback != null)
            {
                return fallback;
            }
            if (token == null || token.Type != JTokenType.String)
            {
                throw Protocol.Invalid(key);
            }
            return (string)token;
        }

        private static bool OptionalBool(JObject p, string key, bool fallback)
        {
            var token = p[key];
            if (token != null && token.Type != JTokenType.Boolean)
            {
                throw Protocol.Invalid(key);
            }
            return token == null ? fallback : (bool)token;
        }

        private JObject Build(JObject p)
        {
            string id = StringParam(p, "building");
            bool batch = p["area"] != null;
            if (batch && (p["x"] != null || p["y"] != null))
            {
                throw Protocol.Invalid("area");
            }
            var area = batch ? ValidateAreaSyntax(p) : new ParsedArea
            {
                IsRect = true, X = Protocol.Integer(p, "x"), Y = Protocol.Integer(p, "y"), W = 1, H = 1
            };
            string orientation = StringParam(p, "orientation", "Neutral");
            switch (orientation)
            {
                case "Neutral": case "R90": case "R180": case "R270": case "FlipH": case "FlipV":
                    break;
                default:
                    throw Protocol.Invalid("orientation");
            }
            List<string> materials = null;
            if (p["materials"] != null)
            {
                var list = p["materials"] as JArray;
                if (list == null || list.Any(item => item.Type != JTokenType.String))
                {
                    throw Protocol.Invalid("materials");
                }
                materials = list.Values<string>().ToList();
            }
            int priority = OptionalPriority(p, 5);
            bool dryRun = OptionalBool(p, "dry_run", false);
            return game.Build(id, orientation, materials, priority, dryRun, batch, () => ResolveAreaCells(area));
        }

        private JObject PreviewMany(JObject p)
        {
            string id = StringParam(p, "building");
            var rawPoints = p["points"] as JArray;
            if (rawPoints == null || rawPoints.Count == 0)
            {
                throw Protocol.Invalid("points");
            }
            var unique = new List<GridPoint>(rawPoints.Count);
            var seen = new HashSet<GridPoint>();
            foreach (var entry in rawPoints)
            {
                var pair = entry as JArray;
                if (pair == null || pair.Count != 2 || pair[0].Type != JTokenType.Integer || pair[1].Type != JTokenType.Integer)
                {
                    throw Protocol.Invalid("points");
                }
                int px, py;
                try { px = checked((int)pair[0]); py = checked((int)pair[1]); }
                catch (OverflowException) { throw Protocol.Invalid("points"); }
                var point = new GridPoint(px, py);
                if (seen.Add(point)) unique.Add(point);
            }
            string orientation = StringParam(p, "orientation", "Neutral");
            switch (orientation)
            {
                case "Neutral": case "R90": case "R180": case "R270": case "FlipH": case "FlipV":
                    break;
                default:
                    throw Protocol.Invalid("orientation");
            }
            List<string> materials = null;
            if (p["materials"] != null)
            {
                var list = p["materials"] as JArray;
                if (list == null || list.Any(item => item.Type != JTokenType.String))
                {
                    throw Protocol.Invalid("materials");
                }
                materials = list.Values<string>().ToList();
            }
            if (unique.Count > 64)
            {
                throw new RpcException(-32002, "请求的区域过大");
            }
            return game.PreviewMany(id, orientation, materials, () =>
            {
                foreach (var pt in unique) Bounds(pt.X, pt.Y, 1, 1);
                return unique;
            });
        }

        private JObject Hello(JObject p)
        {
            if (p["client"] == null || p["client"].Type != JTokenType.String)
            {
                throw Protocol.Invalid("client");
            }
            if (p["protocol"] == null || p["protocol"].Type != JTokenType.Integer
                || p["protocol"].ToString() != "0")
            {
                throw new RpcException(-32600, "协议号不匹配");
            }
            return new JObject
            {
                ["protocol"] = 0,
                ["server"] = "oni-ai-bridge",
                ["server_version"] = "0.4.0",
                ["game_build"] = game.GameBuild,
                ["in_game"] = game.InGame,
                ["capabilities"] = new JArray(capabilities),
                ["events"] = new JArray(game.SupportedEvents)
            };
        }

        private JObject Stats(JObject p)
        {
            var resetToken = p["reset"];
            bool reset = false;
            if (resetToken != null)
            {
                if (resetToken.Type != JTokenType.Boolean)
                {
                    throw Protocol.Invalid("reset");
                }
                reset = (bool)resetToken;
            }
            return dispatcher == null
                ? new JObject { ["uptime_s"] = 0.0, ["methods"] = new JObject() }
                : dispatcher.Stats(reset);
        }

        private JObject Subscribe(JObject p)
        {
            var events = p["events"] as JArray;
            if (events == null || events.Any(e => e.Type != JTokenType.String))
            {
                throw Protocol.Invalid("events");
            }
            var names = events.Select(e => (string)e).ToArray();
            if (names.SequenceEqual(new[] { "*" }))
            {
                names = Protocol.Events;
            }
            else if (names.Any(e => !Protocol.Events.Contains(e)))
            {
                throw Protocol.Invalid("events");
            }
            return new JObject { ["subscribed"] = new JArray(names.Distinct()) };
        }

        private static int OptionalPriority(JObject p, int defaultValue)
        {
            if (p["priority"] == null)
            {
                return defaultValue;
            }
            return RequiredPriority(p);
        }

        private static int RequiredPriority(JObject p)
        {
            int priority = Protocol.Integer(p, "priority");
            if (priority < 1 || priority > 9)
            {
                throw Protocol.Invalid("priority");
            }
            return priority;
        }

        private static HashSet<string> OptionalOrderTypes(JObject p)
        {
            var token = p["types"];
            if (token == null)
            {
                return new HashSet<string>(Protocol.OrderTypes);
            }
            var arr = token as JArray;
            if (arr == null)
            {
                throw Protocol.Invalid("types");
            }
            var result = new HashSet<string>();
            foreach (var item in arr)
            {
                if (item.Type != JTokenType.String)
                {
                    throw Protocol.Invalid("types");
                }
                string name = (string)item;
                if (!Protocol.OrderTypes.Contains(name))
                {
                    throw Protocol.Invalid("types");
                }
                result.Add(name);
            }
            return result;
        }

        private static int OptionalLimit(JObject p, int defaultValue)
        {
            if (p["limit"] == null)
            {
                return defaultValue;
            }
            int limit = Protocol.Integer(p, "limit");
            if (limit < 1 || limit > 1000)
            {
                throw Protocol.Invalid("limit");
            }
            return limit;
        }

        private static int AreaInteger(JToken token)
        {
            if (token == null || token.Type != JTokenType.Integer)
            {
                throw Protocol.Invalid("area");
            }
            try
            {
                return checked((int)token);
            }
            catch (OverflowException)
            {
                throw Protocol.Invalid("area");
            }
        }

        private static ParsedArea ValidateAreaSyntax(JObject p)
        {
            var area = p["area"] as JObject;
            if (area == null || area.Count != 1)
            {
                throw Protocol.Invalid("area");
            }
            if (area["rect"] != null)
            {
                var rect = area["rect"] as JObject;
                if (rect == null)
                {
                    throw Protocol.Invalid("area");
                }
                int x = AreaInteger(rect["x"]);
                int y = AreaInteger(rect["y"]);
                int w = AreaInteger(rect["w"]);
                int h = AreaInteger(rect["h"]);
                if (w <= 0 || h <= 0)
                {
                    throw Protocol.Invalid("area");
                }
                return new ParsedArea { IsRect = true, X = x, Y = y, W = w, H = h };
            }
            if (area["cells"] != null)
            {
                var rawCells = area["cells"] as JArray;
                if (rawCells == null || rawCells.Count == 0)
                {
                    throw Protocol.Invalid("area");
                }
                var unique = new List<GridPoint>(rawCells.Count);
                var seen = new HashSet<GridPoint>();
                foreach (var entry in rawCells)
                {
                    var pair = entry as JArray;
                    if (pair == null || pair.Count != 2)
                    {
                        throw Protocol.Invalid("area");
                    }
                    int cx = AreaInteger(pair[0]);
                    int cy = AreaInteger(pair[1]);
                    var point = new GridPoint(cx, cy);
                    if (seen.Add(point))
                    {
                        unique.Add(point);
                    }
                }
                return new ParsedArea { IsRect = false, Cells = unique };
            }
            throw Protocol.Invalid("area");
        }

        private List<GridPoint> ResolveAreaCells(ParsedArea area, int maxCells = 4096)
        {
            if (area.IsRect)
            {
                if ((long)area.W * area.H > maxCells)
                {
                    throw new RpcException(-32002, "请求的区域过大");
                }
                Bounds(area.X, area.Y, area.W, area.H);
                var list = new List<GridPoint>(area.W * area.H);
                for (int dy = 0; dy < area.H; dy++)
                {
                    for (int dx = 0; dx < area.W; dx++)
                    {
                        list.Add(new GridPoint(area.X + dx, area.Y + dy));
                    }
                }
                return list;
            }
            if (area.Cells.Count > maxCells)
            {
                throw new RpcException(-32002, "请求的区域过大");
            }
            foreach (var pt in area.Cells)
            {
                Bounds(pt.X, pt.Y, 1, 1);
            }
            return area.Cells;
        }

        private JObject ViewArea(int x, int y, JObject p)
        {
            int w = Protocol.Integer(p, "w");
            int h = Protocol.Integer(p, "h");
            if (w <= 0)
            {
                throw Protocol.Invalid("w");
            }
            if (h <= 0)
            {
                throw Protocol.Invalid("h");
            }
            var overlayToken = p["overlay"];
            if (overlayToken != null && overlayToken.Type != JTokenType.String)
            {
                throw Protocol.Invalid("overlay");
            }
            string overlay = overlayToken == null ? "base" : (string)overlayToken;
            if (overlay != "base" && overlay != "oxygen" && overlay != "temperature"
                && overlay != "disease" && overlay != "radiation")
            {
                throw Protocol.Invalid("overlay");
            }
            if ((long)w * h > 4096)
            {
                throw new RpcException(-32002, "请求的区域过大");
            }
            Bounds(x, y, w, h);
            var cells = game.ReadArea(x, y, w, h, overlay);
            var rows = new JArray();
            var used = new SortedSet<char>();
            for (int dy = h - 1; dy >= 0; dy--)
            {
                var row = new char[w];
                for (int dx = 0; dx < w; dx++)
                {
                    row[dx] = Symbol(cells[dy * w + dx], overlay);
                    used.Add(row[dx]);
                }
                rows.Add(new string(row));
            }
            var actualLegend = new JObject();
            foreach (char c in used)
            {
                actualLegend[c.ToString()] = OverlayLegend(overlay, c);
            }
            return new JObject
            {
                ["x"] = x,
                ["y"] = y,
                ["w"] = w,
                ["h"] = h,
                ["overlay"] = overlay,
                ["rows"] = rows,
                ["legend"] = actualLegend
            };
        }

        private void Bounds(int x, int y, int w, int h)
        {
            if (x < 0 || y < 0 || (long)x + w > game.Width || (long)y + h > game.Height)
            {
                throw new RpcException(-32001, "坐标或区域越界");
            }
        }

        private static int Band(double value)
        {
            return Math.Max(0, Math.Min(9, (int)Math.Floor(value)));
        }

        private static string OverlayLegend(string overlay, char c)
        {
            if (c == '?') return Legend[c];
            if (overlay == "disease") return c == '.' ? "无病菌" : "病菌数量级档位 " + c;
            if (overlay == "radiation") return c == '.' ? "无辐射" : "辐射强度档位 " + c;
            return Legend.ContainsKey(c)
                ? Legend[c]
                : (overlay == "oxygen" ? "可呼吸气体质量档位 " : "温度档位 ") + c;
        }

        private static char Symbol(CellSnapshot cell, string overlay)
        {
            if (!cell.Explored)
            {
                return '?';
            }
            if (overlay == "disease")
            {
                return cell.DiseaseCount <= 0 ? '.'
                    : (char)('0' + Math.Max(1, Math.Min(9, (int)Math.Floor(Math.Log10(cell.DiseaseCount)) + 1)));
            }
            if (overlay == "radiation")
            {
                return cell.RadiationRads < 1.0 ? '.'
                    : (char)('0' + Math.Max(1, Math.Min(9, (int)Math.Floor(cell.RadiationRads / 50.0) + 1)));
            }
            if (overlay == "temperature")
            {
                return cell.State == CellState.Vacuum ? ' '
                    : (char)('0' + Band((cell.TemperatureC + 20) * 9 / 120));
            }
            if (overlay == "oxygen")
            {
                return cell.State == CellState.Solid ? '#'
                    : (char)('0' + Band(cell.BreathableElement ? cell.MassKg / 0.2 : 0));
            }
            if ((cell.Objects & CellObjects.Duplicant) != 0)
            {
                return '@';
            }
            if ((cell.Objects & CellObjects.PrintingPod) != 0)
            {
                return 'P';
            }
            if ((cell.Objects & CellObjects.Building) != 0)
            {
                return 'B';
            }
            if ((cell.Objects & CellObjects.Tile) != 0)
            {
                return '=';
            }
            if ((cell.Objects & CellObjects.Ladder) != 0)
            {
                return 'H';
            }
            if ((cell.Objects & CellObjects.BuildOrder) != 0)
            {
                return '+';
            }
            if ((cell.Objects & CellObjects.DigOrder) != 0)
            {
                return 'x';
            }
            if (cell.State == CellState.Solid)
            {
                return '#';
            }
            if (cell.State == CellState.Liquid)
            {
                return '~';
            }
            if (cell.State == CellState.Vacuum)
            {
                return ' ';
            }
            return cell.BreathableElement && cell.MassKg >= 0.05 ? '.' : ',';
        }
    }
}
