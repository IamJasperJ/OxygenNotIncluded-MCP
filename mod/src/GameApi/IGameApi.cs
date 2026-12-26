using System;
using System.Collections.Generic;
using Newtonsoft.Json.Linq;

namespace OniAiBridge.GameApi
{
    public enum CellState
    {
        Solid,
        Liquid,
        Gas,
        Vacuum
    }

    [Flags]
    public enum CellObjects
    {
        None = 0,
        Duplicant = 1,
        PrintingPod = 2,
        Building = 4,
        Tile = 8,
        Ladder = 16,
        BuildOrder = 32,
        DigOrder = 64
    }

    public struct GridPoint : IEquatable<GridPoint>
    {
        public int X;

        public int Y;

        public GridPoint(int x, int y)
        {
            X = x;
            Y = y;
        }

        public bool Equals(GridPoint other)
        {
            return X == other.X && Y == other.Y;
        }

        public override bool Equals(object obj)
        {
            return obj is GridPoint && Equals((GridPoint)obj);
        }

        public override int GetHashCode()
        {
            return (X * 397) ^ Y;
        }
    }

    // Lightweight DTO: no JSON allocation and no Unity/game types cross the boundary.
    public struct CellSnapshot
    {
        public bool Explored;

        public CellState State;

        public bool BreathableElement;

        public double MassKg;

        public double TemperatureC;

        public int DiseaseCount;

        public double RadiationRads;

        public CellObjects Objects;
    }

    // The composed facade preserves the existing handler entry point.
    // Domain interfaces allow future services to depend on only the operations they use.
    public interface IGameApi : IGameSessionApi, IWorldReadApi, IBuildingCatalogApi, IOrdersApi, IManagementApi
    {
    }

    public interface IGameSessionApi
    {
        bool InGame { get; }

        int GameBuild { get; }

        string[] SupportedEvents { get; }

        JObject TimeState();

        JObject SetPaused(bool paused);

        JObject SetSpeed(int speed);
    }

    public interface IWorldReadApi
    {
        int Width { get; }

        int Height { get; }

        JObject Summary();

        JObject Inspect(int x, int y);

        // Row-major from bottom-left: index = dy * width + dx.
        CellSnapshot[] ReadArea(int x, int y, int width, int height, string overlay);
    }

    public interface IBuildingCatalogApi
    {
        JObject ListBuildings(bool onlyAvailable, string query);

        JObject GetBuilding(string id);
    }

    public interface IOrdersApi
    {
        JObject Dig(IList<GridPoint> cells, int priority);

        JObject CancelOrders(IList<GridPoint> cells, ICollection<string> types);

        JObject SetPriority(IList<GridPoint> cells, int priority);

        JObject Build(string id, string orientation, IList<string> materials, int priority, bool dryRun,
            bool batch, Func<IList<GridPoint>> resolveCells);

        JObject PreviewMany(string id, string orientation, IList<string> materials, Func<IList<GridPoint>> resolvePoints);

        JObject Deconstruct(IList<GridPoint> cells, bool includeUtilities);

        JObject ListOrders(ICollection<string> types, int limit);
    }
}
