using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.Diagnostics;
using System.Runtime.ExceptionServices;
using System.Threading;
using System.Threading.Tasks;
using Newtonsoft.Json.Linq;
using OniAiBridge.Net;

namespace OniAiBridge
{
    // The GameApi host calls Pump from Update; no game/Unity types here.
    public sealed class MainThreadDispatcher
    {
        private sealed class Work
        {
            public string Method;

            public Func<JObject> Action;

            public JObject Result;

            public ExceptionDispatchInfo Error;

            public readonly TaskCompletionSource<bool> Done =
                new TaskCompletionSource<bool>(TaskCreationOptions.RunContinuationsAsynchronously);

            public int State; // 0 queued, 1 running, 2 cancelled
        }

        private sealed class MethodStat
        {
            public int Count;

            public double TotalMs;

            public double MaxMs;

            public double LastMs;
        }

        private readonly ConcurrentQueue<Work> queue = new ConcurrentQueue<Work>();

        private readonly Stopwatch uptime = Stopwatch.StartNew();

        private readonly object statsLock = new object();

        private readonly Dictionary<string, MethodStat> stats = new Dictionary<string, MethodStat>();

        private int statsGeneration;

        public JObject Invoke(Func<JObject> action)
        {
            return Invoke(null, action);
        }

        public JObject Invoke(string method, Func<JObject> action)
        {
            var work = new Work { Method = method, Action = action };
            queue.Enqueue(work);
            if (!work.Done.Task.Wait(TimeSpan.FromSeconds(5)))
            {
                Interlocked.CompareExchange(ref work.State, 2, 0);
                // A queued timed-out mutation must never run later.
                throw new RpcException(-32003, "主线程执行超时");
            }
            if (work.Error != null)
            {
                work.Error.Throw();
            }
            return work.Result;
        }

        public JObject Stats(bool reset)
        {
            lock (statsLock)
            {
                var methods = new JObject();
                foreach (var entry in stats)
                {
                    var stat = entry.Value;
                    methods[entry.Key] = new JObject
                    {
                        ["count"] = stat.Count,
                        ["avg_ms"] = stat.TotalMs / stat.Count,
                        ["max_ms"] = stat.MaxMs,
                        ["last_ms"] = stat.LastMs
                    };
                }
                if (reset)
                {
                    stats.Clear();
                    statsGeneration++;
                }
                return new JObject
                {
                    ["uptime_s"] = uptime.Elapsed.TotalSeconds,
                    ["methods"] = methods
                };
            }
        }

        private void Record(string method, double elapsedMs)
        {
            lock (statsLock)
            {
                MethodStat stat;
                if (!stats.TryGetValue(method, out stat))
                {
                    stat = new MethodStat();
                    stats[method] = stat;
                }
                stat.Count++;
                stat.TotalMs += elapsedMs;
                if (stat.Count == 1 || elapsedMs > stat.MaxMs)
                {
                    stat.MaxMs = elapsedMs;
                }
                stat.LastMs = elapsedMs;
            }
        }

        public void Pump()
        {
            Work work;
            int count = 0;
            while (count++ < 128 && queue.TryDequeue(out work))
            {
                if (Interlocked.CompareExchange(ref work.State, 1, 0) != 0)
                {
                    continue;
                }
                int generation = statsGeneration;
                long started = Stopwatch.GetTimestamp();
                try
                {
                    work.Result = work.Action();
                    double elapsedMs = (Stopwatch.GetTimestamp() - started) * 1000.0 / Stopwatch.Frequency;
                    if (!string.IsNullOrEmpty(work.Method) && generation == statsGeneration)
                    {
                        Record(work.Method, elapsedMs);
                    }
                }
                catch (Exception error)
                {
                    work.Error = ExceptionDispatchInfo.Capture(error);
                }
                finally
                {
                    work.Done.TrySetResult(true);
                }
            }
        }
    }
}
