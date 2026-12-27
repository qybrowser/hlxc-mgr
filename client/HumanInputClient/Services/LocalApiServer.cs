using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;

namespace HumanInputClient.Services;

/// <summary>A small loopback-only HTTP API with no HTTP.sys URL reservation requirement.</summary>
public sealed partial class LocalApiServer
{
    private const string TokenHeader = "X-Agent-Token";
    private const int MaxHeaderBytes = 32 * 1024;
    private const int MaxRequestBytes = 256 * 1024;
    private static readonly byte[] HeaderTerminator = [13, 10, 13, 10];
    private static readonly JsonSerializerOptions JsonOptions = new() { PropertyNameCaseInsensitive = true };

    private readonly InputAutomationService _input;
    private TcpListener? _listener;
    private CancellationTokenSource? _shutdown;
    private Task? _acceptTask;
    private readonly System.Collections.Concurrent.ConcurrentDictionary<int,Task> _activeHandlers = new();
    private int _handlerSerial;

    public LocalApiServer(InputAutomationService input, string token = "")
    {
        _input = input;
        Token = token;
    }

    public string Token { get; set; }
    public bool IsRunning => _listener is not null;
    public int? Port { get; private set; }

    public Task StartAsync(int port)
    {
        if (port is < 1024 or > 65535)
            throw new ArgumentOutOfRangeException(nameof(port), "Port must be between 1024 and 65535.");
        if (IsRunning) throw new InvalidOperationException("The local API server is already running.");

        var listener = new TcpListener(IPAddress.Loopback, port);
        listener.Start(64);
        _listener = listener;
        _shutdown = new CancellationTokenSource();
        Port = port;
        _acceptTask = AcceptLoopAsync(listener, _shutdown.Token);
        return Task.CompletedTask;
    }

    public async Task StopAsync()
    {
        var listener = _listener;
        var shutdown = _shutdown;
        var acceptTask = _acceptTask;
        _listener = null;
        _shutdown = null;
        _acceptTask = null;
        Port = null;

        if (shutdown is null) return;
        shutdown.Cancel();
        listener?.Stop();
        if (acceptTask is not null)
        {
            try { await acceptTask.ConfigureAwait(false); }
            catch (SocketException) { }
            catch (ObjectDisposedException) { }
        }
        try { await Task.WhenAll(_activeHandlers.Values.ToArray()).WaitAsync(TimeSpan.FromSeconds(3)).ConfigureAwait(false); }
        catch (OperationCanceledException) { }
        catch (TimeoutException) { }
        shutdown.Dispose();
    }

    private async Task AcceptLoopAsync(TcpListener listener, CancellationToken cancellationToken)
    {
        while (!cancellationToken.IsCancellationRequested)
        {
            TcpClient client;
            try
            {
                client = await listener.AcceptTcpClientAsync(cancellationToken).ConfigureAwait(false);
            }
            catch (OperationCanceledException) when (cancellationToken.IsCancellationRequested) { break; }
            catch (SocketException) when (cancellationToken.IsCancellationRequested) { break; }
            catch (ObjectDisposedException) when (cancellationToken.IsCancellationRequested) { break; }

            var id=Interlocked.Increment(ref _handlerSerial);
            var handler=HandleClientSafelyAsync(client,cancellationToken);
            _activeHandlers[id]=handler;
            _ = handler.ContinueWith(completed => { _activeHandlers.TryRemove(id,out var removed); },TaskScheduler.Default);
        }
    }

    private async Task HandleClientSafelyAsync(TcpClient client, CancellationToken cancellationToken)
    {
        using (client)
        {
            try
            {
                var request = await ReadRequestAsync(client.GetStream(), cancellationToken).ConfigureAwait(false);
                await HandleRequestAsync(client.GetStream(), request, cancellationToken).ConfigureAwait(false);
            }
            catch (OperationCanceledException) { }
            catch (ApiRequestException ex)
            {
                try { await WriteJsonAsync(client.GetStream(), 400, new { ok = false, error = ex.Message }, CancellationToken.None).ConfigureAwait(false); }
                catch { }
            }
            catch (JsonException ex)
            {
                try { await WriteJsonAsync(client.GetStream(), 400, new { ok = false, error = $"Invalid JSON: {ex.Message}" }, CancellationToken.None).ConfigureAwait(false); }
                catch { }
            }
            catch (ArgumentOutOfRangeException ex)
            {
                try { await WriteJsonAsync(client.GetStream(), 400, new { ok = false, error = ex.Message }, CancellationToken.None).ConfigureAwait(false); }
                catch { }
            }
            catch (Exception ex)
            {
                try { await WriteJsonAsync(client.GetStream(), 500, new { ok = false, error = ex.Message }, CancellationToken.None).ConfigureAwait(false); }
                catch { }
            }
        }
    }

    private async Task HandleRequestAsync(NetworkStream stream, HttpRequest request, CancellationToken cancellationToken)
    {
        if (request.Method == "GET" && request.Path == "/health")
        {
            await WriteJsonAsync(stream, 200, new { ok = true, service = "HumanInputClient", port = Port, instance_id = InstanceId, managed = InstanceId.Length > 0 }, cancellationToken)
                .ConfigureAwait(false);
            return;
        }

        if (!string.IsNullOrEmpty(Token) && !HasValidToken(request.Headers.GetValueOrDefault(TokenHeader)))
        {
            await WriteJsonAsync(stream, 401, new { ok = false, error = "Missing or invalid X-Agent-Token." }, cancellationToken)
                .ConfigureAwait(false);
            return;
        }

        if (request.Method != "POST")
        {
            await WriteJsonAsync(stream, 405, new { ok = false, error = "Use POST for input operations." }, cancellationToken)
                .ConfigureAwait(false);
            return;
        }

        if (await HandleManagedAsync(stream, request, cancellationToken)) return;
        var body = Encoding.UTF8.GetString(request.Body);
        switch (request.Path)
        {
            case "/api/v1/window/activate":
            {
                var args = Deserialize<ActivateWindowRequest>(body);
                WindowActivationService.ActivateProcessWindow(args.ProcessId);
                break;
            }
            case "/api/v1/mouse/click":
            {
                var args = Deserialize<ClickRequest>(body);
                if (!Enum.TryParse<MouseButtonKind>(args.Button, true, out var button))
                    throw new ApiRequestException("button must be left, right, or middle.");
                await _input.ClickMouseAsync(args.X, args.Y, args.Width, args.Height, button, cancellationToken,
                        path: ToPath(args.Path))
                    .ConfigureAwait(false);
                break;
            }
            case "/api/v1/mouse/move":
            case "/api/v1/mouse/glide":
            {
                var args = Deserialize<PointRequest>(body);
                await _input.MoveMouseAsync(args.X, args.Y, cancellationToken, path: ToPath(args.Path))
                    .ConfigureAwait(false);
                break;
            }
            case "/api/v1/mouse/preview":
            {
                var args = Deserialize<PointRequest>(body);
                var plan = await _input.PlanPathAsync(args.X, args.Y, cancellationToken, ToPath(args.Path))
                    .ConfigureAwait(false);
                var samples = plan.Points
                    .Select(point => new { x = point.X, y = point.Y, delay = Math.Round(point.DelayMs, 1) })
                    .ToArray();
                await WriteJsonAsync(stream, 200, new
                {
                    ok = true,
                    startX = plan.StartX,
                    startY = plan.StartY,
                    source = plan.FromModel ? "model" : "builtin",
                    count = samples.Length,
                    durationMs = Math.Round(plan.Points.Sum(point => point.DelayMs), 1),
                    points = samples
                }, cancellationToken).ConfigureAwait(false);
                return;
            }
            case "/api/v1/mouse/scroll":
            {
                var args = Deserialize<ScrollRequest>(body);
                await _input.ScrollMouseAsync(args.X, args.Y, args.Notches, cancellationToken).ConfigureAwait(false);
                break;
            }
            case "/api/v1/keyboard/type":
            {
                var args = Deserialize<TypeRequest>(body);
                await _input.TypeTextAsync(args.Text, args.UseClipboard, cancellationToken,
                        options: args.ToOptions(_input.Typing))
                    .ConfigureAwait(false);
                break;
            }
            case "/api/v1/keyboard/preview":
            {
                var args = Deserialize<TypeRequest>(body);
                var text = args.Text ?? string.Empty;
                if (text.Length == 0) throw new ApiRequestException("text is required for a preview.");
                var plan = _input.PlanTyping(text, args.ToOptions(_input.Typing));
                var buffer = new System.Text.StringBuilder();
                var ops = new List<object>(plan.Count);
                foreach (var op in plan)
                {
                    if (op.Kind == TypingOpKind.Backspace) buffer.Length = Math.Max(0, buffer.Length - 1);
                    else buffer.Append(op.Text);
                    ops.Add(new { kind = op.Kind == TypingOpKind.Backspace ? "backspace" : "char",
                        text = op.Text, delay = Math.Round(op.DelayMs, 1) });
                }
                await WriteJsonAsync(stream, 200, new
                {
                    ok = true,
                    count = ops.Count,
                    durationMs = Math.Round(plan.Sum(op => op.DelayMs), 1),
                    backspaces = plan.Count(op => op.Kind == TypingOpKind.Backspace),
                    result = buffer.ToString(),
                    matches = buffer.ToString() == text,
                    ops
                }, cancellationToken).ConfigureAwait(false);
                return;
            }
            default:
                await WriteJsonAsync(stream, 404, new { ok = false, error = "Unknown endpoint." }, cancellationToken)
                    .ConfigureAwait(false);
                return;
        }

        await WriteJsonAsync(stream, 200, new { ok = true }, cancellationToken).ConfigureAwait(false);
    }

    private static async Task<HttpRequest> ReadRequestAsync(NetworkStream stream, CancellationToken cancellationToken)
    {
        using var buffer = new MemoryStream();
        var chunk = new byte[4096];
        var headerEnd = -1;
        while (headerEnd < 0)
        {
            var read = await stream.ReadAsync(chunk, cancellationToken).ConfigureAwait(false);
            if (read == 0) throw new ApiRequestException("Connection closed before HTTP headers were complete.");
            buffer.Write(chunk, 0, read);
            headerEnd = FindHeaderEnd(buffer.GetBuffer().AsSpan(0, (int)buffer.Length));
            if (headerEnd < 0 && buffer.Length > MaxHeaderBytes)
                throw new ApiRequestException("HTTP headers are too large.");
        }

        var allBytes = buffer.GetBuffer();
        var headerText = Encoding.ASCII.GetString(allBytes, 0, headerEnd);
        var lines = headerText.Split("\r\n", StringSplitOptions.None);
        var requestLine = lines[0].Split(' ', StringSplitOptions.RemoveEmptyEntries);
        if (requestLine.Length < 2) throw new ApiRequestException("Malformed HTTP request line.");

        var headers = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        foreach (var line in lines.Skip(1))
        {
            var separator = line.IndexOf(':');
            if (separator <= 0) continue;
            headers[line[..separator].Trim()] = line[(separator + 1)..].Trim();
        }

        if (headers.ContainsKey("Transfer-Encoding"))
            throw new ApiRequestException("Chunked request bodies are not supported; send a Content-Length body.");
        var contentLength = 0;
        if (headers.TryGetValue("Content-Length", out var contentLengthText)
            && (!int.TryParse(contentLengthText, out contentLength) || contentLength < 0))
            throw new ApiRequestException("Invalid Content-Length.");
        if (contentLength > MaxRequestBytes) throw new ApiRequestException("Request body is too large.");

        var bodyOffset = headerEnd + HeaderTerminator.Length;
        var body = new byte[contentLength];
        var available = Math.Min(contentLength, (int)buffer.Length - bodyOffset);
        if (available > 0) Array.Copy(allBytes, bodyOffset, body, 0, available);
        var copied = available;
        while (copied < contentLength)
        {
            var read = await stream.ReadAsync(body.AsMemory(copied, contentLength - copied), cancellationToken)
                .ConfigureAwait(false);
            if (read == 0) throw new ApiRequestException("Connection closed before request body was complete.");
            copied += read;
        }

        var path = requestLine[1].Split('?', 2)[0].TrimEnd('/');
        if (string.IsNullOrEmpty(path)) path = "/";
        return new HttpRequest(requestLine[0].ToUpperInvariant(), path, headers, body);
    }

    private static int FindHeaderEnd(ReadOnlySpan<byte> bytes)
    {
        for (var i = 0; i <= bytes.Length - HeaderTerminator.Length; i++)
        {
            if (bytes[i] == 13 && bytes[i + 1] == 10 && bytes[i + 2] == 13 && bytes[i + 3] == 10)
                return i;
        }
        return -1;
    }

    private bool HasValidToken(string? candidate)
    {
        if (string.IsNullOrEmpty(candidate)) return false;
        var expectedBytes = Encoding.UTF8.GetBytes(Token);
        var candidateBytes = Encoding.UTF8.GetBytes(candidate);
        return candidateBytes.Length == expectedBytes.Length
               && CryptographicOperations.FixedTimeEquals(candidateBytes, expectedBytes);
    }

    private static T Deserialize<T>(string body)
        => JsonSerializer.Deserialize<T>(body, JsonOptions)
           ?? throw new ApiRequestException("A JSON request body is required.");

    private static async Task WriteJsonAsync(
        NetworkStream stream,
        int statusCode,
        object value,
        CancellationToken cancellationToken)
    {
        var body = JsonSerializer.SerializeToUtf8Bytes(value);
        var header = BuildResponseHeader(statusCode, "application/json; charset=utf-8", body.Length);
        await stream.WriteAsync(Encoding.ASCII.GetBytes(header), cancellationToken).ConfigureAwait(false);
        await stream.WriteAsync(body, cancellationToken).ConfigureAwait(false);
        await stream.FlushAsync(cancellationToken).ConfigureAwait(false);
    }

    private static string BuildResponseHeader(
        int statusCode,
        string contentType,
        int contentLength)
    {
        var reason = statusCode switch
        {
            200 => "OK",
            204 => "No Content",
            400 => "Bad Request",
            401 => "Unauthorized",
            403 => "Forbidden",
            404 => "Not Found",
            405 => "Method Not Allowed",
            _ => "Internal Server Error"
        };
        var builder = new StringBuilder()
            .Append("HTTP/1.1 ").Append(statusCode).Append(' ').Append(reason).Append("\r\n")
            .Append("Content-Type: ").Append(contentType).Append("\r\n")
            .Append("Content-Length: ").Append(contentLength).Append("\r\n")
            .Append("Connection: close\r\n");
        return builder.Append("\r\n").ToString();
    }

    private sealed record HttpRequest(string Method, string Path, Dictionary<string, string> Headers, byte[] Body);
    private sealed record ActivateWindowRequest(int ProcessId);
    private sealed record PathSample(double X, double Y, double Delay = 8);
    private sealed record ClickRequest(int X, int Y, int Width = 1, int Height = 1, string Button = "left",
        PathSample[]? Path = null);
    private sealed record PointRequest(int X, int Y, PathSample[]? Path = null);
    private sealed record ScrollRequest(int X, int Y, int Notches);
    private sealed record TypeRequest(string? Text = null, bool UseClipboard = false, double? Wpm = null,
        double? ErrorRate = null, bool? AllowTypos = null, int? Seed = null)
    {
        public TypingOptions ToOptions(TypingOptions defaults) => new()
        {
            Wpm = (Wpm ?? defaults.Wpm).Clamp(15, 200),
            WpmStd = defaults.WpmStd,
            ErrorRate = (ErrorRate ?? defaults.ErrorRate).Clamp(0, 0.2),
            SwapRate = defaults.SwapRate,
            CjkErrorRate = defaults.CjkErrorRate,
            AllowTypos = AllowTypos ?? defaults.AllowTypos,
            CjkScale = defaults.CjkScale,
            Layout = defaults.Layout,
            Seed = Seed
        };
    }

    /// <summary>Validates an optional client-supplied trajectory; null keeps the server-side source.</summary>
    private static IReadOnlyList<PathPoint>? ToPath(PathSample[]? samples)
    {
        if (samples is null || samples.Length == 0) return null;
        if (samples.Length is < 2 or > 4000)
            throw new ApiRequestException("path must hold between 2 and 4000 samples.");
        var points = new List<PathPoint>(samples.Length);
        foreach (var sample in samples)
        {
            if (!double.IsFinite(sample.X) || !double.IsFinite(sample.Y) || !double.IsFinite(sample.Delay)
                || Math.Abs(sample.X) > 100_000 || Math.Abs(sample.Y) > 100_000
                || sample.Delay is < 0 or > 2000)
                throw new ApiRequestException("path contains an invalid sample.");
            points.Add(new PathPoint((int)Math.Round(sample.X), (int)Math.Round(sample.Y), sample.Delay));
        }
        return points;
    }

    private sealed class ApiRequestException(string message) : Exception(message)
    {
    }
}
