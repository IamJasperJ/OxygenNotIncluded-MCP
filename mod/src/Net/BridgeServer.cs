using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Net;
using System.Net.Sockets;
using System.Reflection;
using System.Text;
using System.Threading;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using OniAiBridge.Handlers;

namespace OniAiBridge.Net
{
    public sealed class BridgeServer : IDisposable
    {
        private readonly TcpListener listener = new TcpListener(IPAddress.Loopback, Protocol.Port);

        private readonly MainThreadDispatcher dispatcher;

        private readonly RequestHandlers handlers;

        private readonly System.Action<Exception> logError;

        private readonly System.Action<string> logInfo;

        private readonly object clientsLock = new object();

        private readonly HashSet<Connection> clients = new HashSet<Connection>();

        private volatile bool running;

        private sealed class Connection
        {
            public TcpClient Client;

            public Stream Stream;

            public string Peer;

            public readonly BlockingCollection<byte[]> Outbound = new BlockingCollection<byte[]>(256);

            public readonly object SubscriptionLock = new object();

            public HashSet<string> Subscriptions = new HashSet<string>();

            public void Send(JObject message)
            {
                PlainText.CleanMessage(message);
                var bytes = Encoding.UTF8.GetBytes(message.ToString(Formatting.None) + "\n");
                if (bytes.Length - 1 > Protocol.MaxLineBytes)
                {
                    if (message["id"] == null)
                    {
                        Client.Close();
                        throw new IOException("Event exceeds maximum message size");
                    }
                    var error = new JObject {
                        ["jsonrpc"] = "2.0", ["id"] = message["id"].DeepClone(),
                        ["error"] = new JObject { ["code"] = -32002, ["message"] = "返回数据过大，请缩小查询范围或分页" }
                    };
                    bytes = Encoding.UTF8.GetBytes(error.ToString(Formatting.None) + "\n");
                }
                if (!Outbound.TryAdd(bytes))
                {
                    Client.Close();
                    throw new IOException("Client output queue full");
                }
            }
        }

        public BridgeServer(
            MainThreadDispatcher dispatcher,
            RequestHandlers handlers,
            System.Action<string> logInfo,
            System.Action<Exception> logError)
        {
            this.dispatcher = dispatcher;
            this.handlers = handlers;
            this.logInfo = logInfo ?? throw new ArgumentNullException(nameof(logInfo));
            this.logError = logError ?? throw new ArgumentNullException(nameof(logError));
        }

        public bool Start()
        {
            try
            {
                listener.Start();
                running = true;
                new Thread(Accept) { IsBackground = true, Name = "OniAiBridge accept" }.Start();
                logInfo("[OniAiBridge] 桥接服务开始监听 127.0.0.1:" + Protocol.Port);
                return true;
            }
            catch (Exception error)
            {
                running = false;
                listener.Stop();
                logError(new InvalidOperationException(
                    "[OniAiBridge] 无法监听 127.0.0.1:" + Protocol.Port + "：" + error.Message, error));
                return false;
            }
        }

        private void Accept()
        {
            while (running)
            {
                try
                {
                    var client = listener.AcceptTcpClient();
                    client.NoDelay = true;
                    client.SendTimeout = 1000;
                    var connection = new Connection
                    {
                        Client = client,
                        Stream = client.GetStream(),
                        Peer = Convert.ToString(client.Client.RemoteEndPoint)
                    };
                    lock (clientsLock)
                    {
                        clients.Add(connection);
                    }
                    logInfo("[OniAiBridge] 客户端已连接：" + connection.Peer);
                    new Thread(() => Write(connection))
                    {
                        IsBackground = true,
                        Name = "OniAiBridge write"
                    }.Start();
                    new Thread(() => Read(connection))
                    {
                        IsBackground = true,
                        Name = "OniAiBridge read"
                    }.Start();
                }
                catch (SocketException error)
                {
                    if (!running)
                    {
                        return;
                    }
                    logError(error);
                }
                catch (ObjectDisposedException)
                {
                    return;
                }
            }
        }

        private static void Write(Connection connection)
        {
            try
            {
                foreach (var bytes in connection.Outbound.GetConsumingEnumerable())
                {
                    connection.Stream.Write(bytes, 0, bytes.Length);
                }
            }
            catch (Exception error) when (IsTransportError(error))
            {
                connection.Client.Close();
            }
            finally
            {
                connection.Client.Close();
            }
        }

        private static bool IsTransportError(Exception error)
        {
            return error is IOException || error is SocketException || error is ObjectDisposedException;
        }

        private static byte[] ReadLine(Stream stream)
        {
            using (var buffer = new MemoryStream())
            {
                while (true)
                {
                    int b = stream.ReadByte();
                    if (b < 0)
                    {
                        return null;
                    }
                    if (b == '\n')
                    {
                        return buffer.ToArray();
                    }
                    if (buffer.Length >= Protocol.MaxLineBytes)
                    {
                        throw new RpcException(-32600, "单行超过 1 MiB");
                    }
                    buffer.WriteByte((byte)b);
                }
            }
        }

        private static JObject ParseRequest(byte[] line, out JToken id)
        {
            JToken token;
            try
            {
                token = JToken.Parse(new UTF8Encoding(false, true).GetString(line));
            }
            catch (Exception error) when (error is JsonException || error is DecoderFallbackException)
            {
                throw new RpcException(-32700, "JSON 解析失败");
            }
            var request = token as JObject;
            var idToken = request == null ? null : request["id"];
            bool validId = idToken != null
                && (idToken.Type == JTokenType.Integer || idToken.Type == JTokenType.Float
                    || idToken.Type == JTokenType.String || idToken.Type == JTokenType.Null);
            id = validId ? idToken.DeepClone() : JValue.CreateNull();
            if (request == null || request["jsonrpc"] == null
                || request["jsonrpc"].Type != JTokenType.String || (string)request["jsonrpc"] != "2.0"
                || !validId || request["method"] == null || request["method"].Type != JTokenType.String)
            {
                throw new RpcException(-32600, "非法请求");
            }
            return request;
        }

        private static void SendError(Connection connection, JToken id, RpcException error)
        {
            var detail = new JObject { ["code"] = error.Code, ["message"] = error.Message };
            if (error.DataValue != null)
            {
                detail["data"] = error.DataValue;
            }
            connection.Send(new JObject { ["jsonrpc"] = "2.0", ["id"] = id, ["error"] = detail });
        }

        private void Read(Connection connection)
        {
            bool hello = false;
            var input = new BufferedStream(connection.Stream, 4096);
            try
            {
                while (running)
                {
                    JToken id = JValue.CreateNull();
                    byte[] line;
                    try
                    {
                        line = ReadLine(input);
                    }
                    catch (RpcException error)
                    {
                        SendError(connection, id, error);
                        line = null;
                    }
                    if (line == null)
                    {
                        // The writer drains the oversized-line error before closing.
                        break;
                    }
                    try
                    {
                        var request = ParseRequest(line, out id);
                        string method = (string)request["method"];
                        if (!hello && method != "bridge.hello")
                        {
                            throw new RpcException(-32600, "第一条请求必须是 bridge.hello");
                        }
                        JToken parameters = request["params"] ?? new JObject();
                        var result = dispatcher.Invoke(method, () => handlers.Handle(method, parameters));
                        if (method == "bridge.hello")
                        {
                            hello = true;
                        }
                        if (method == "events.subscribe")
                        {
                            lock (connection.SubscriptionLock)
                            {
                                connection.Subscriptions = new HashSet<string>(
                                    ((JArray)result["subscribed"]).Select(e => (string)e));
                            }
                        }
                        connection.Send(new JObject { ["jsonrpc"] = "2.0", ["id"] = id, ["result"] = result });
                    }
                    catch (RpcException error)
                    {
                        SendError(connection, id, error);
                    }
                    catch (Exception error)
                    {
                        logError(error);
                        var cause = error;
                        while (cause is TargetInvocationException && cause.InnerException != null)
                        {
                            cause = cause.InnerException;
                        }
                        SendError(connection, id, new RpcException(
                            -32603, cause.GetType().FullName + ": " + cause.Message));
                    }
                }
            }
            catch (Exception error) when (IsTransportError(error))
            {
                // A genuinely broken transport cannot deliver a JSON-RPC response.
            }
            finally
            {
                lock (clientsLock)
                {
                    clients.Remove(connection);
                }
                connection.Outbound.CompleteAdding();
                logInfo("[OniAiBridge] 客户端已断开：" + connection.Peer);
            }
        }

        public void Publish(string method, JObject parameters)
        {
            Connection[] snapshot;
            lock (clientsLock)
            {
                snapshot = clients.ToArray();
            }
            foreach (var connection in snapshot)
            {
                bool subscribed;
                lock (connection.SubscriptionLock)
                {
                    subscribed = connection.Subscriptions.Contains(method);
                }
                if (!subscribed)
                {
                    continue;
                }
                var message = new JObject
                {
                    ["jsonrpc"] = "2.0",
                    ["method"] = method,
                    ["params"] = parameters.DeepClone()
                };
                try
                {
                    connection.Send(message);
                }
                catch (Exception error) when (IsTransportError(error) || error is InvalidOperationException)
                {
                    connection.Client.Close();
                }
            }
        }

        public void Dispose()
        {
            running = false;
            listener.Stop();
            lock (clientsLock)
            {
                foreach (var connection in clients)
                {
                    connection.Client.Close();
                }
            }
        }
    }
}
