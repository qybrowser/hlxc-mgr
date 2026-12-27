using System.Net.Http;
using System.Text;
using System.Text.Json;

namespace HumanInputClient.Services;

/// <summary>One replayed sample: absolute screen pixel plus the wait before moving there.</summary>
public readonly record struct PathPoint(int X, int Y, double DelayMs);

/// <summary>
/// Client for the local MIME-mouse trajectory service (mime_sidecar.py). The model lives in
/// Python; this class only asks for a path and hands back the same {x, y, delay} shape that the
/// model's own generate.py emits. When the service is not running every call returns null and the
/// caller falls back to <see cref="HumanMousePath.Generate"/>.
/// </summary>
public sealed class MimeTrajectoryClient : IDisposable
{
    private static readonly TimeSpan SuspendAfterFailure = TimeSpan.FromSeconds(45);

    private readonly HttpClient _http;
    private DateTime _suspendedUntil = DateTime.MinValue;
    private int _consecutiveFailures;
    private int _warmupStarted;

    public MimeTrajectoryClient(string baseUrl, int timeoutMs = 6000)
    {
        var url = string.IsNullOrWhiteSpace(baseUrl) ? "http://127.0.0.1:9021" : baseUrl.Trim();
        _http = new HttpClient
        {
            BaseAddress = new Uri(url.TrimEnd('/') + "/"),
            Timeout = TimeSpan.FromMilliseconds(Math.Clamp(timeoutMs, 300, 15000))
        };
    }

    /// <summary>Moves shorter than this stay on the built-in generator; the model adds little there.</summary>
    public int MinimumDistance { get; set; } = 44;

    public bool Suspended => DateTime.UtcNow < _suspendedUntil;

    public string? LastError { get; private set; }

    /// <summary>Loads the model in the service ahead of the first real request (fire and forget).</summary>
    public void Warmup()
    {
        if (Interlocked.Exchange(ref _warmupStarted, 1) == 1) return;
        _ = Task.Run(async () =>
        {
            try { using var _ = await _http.PostAsync("warmup", null).ConfigureAwait(false); }
            catch (Exception) { /* the first real call decides whether the service is usable */ }
        });
    }

    /// <summary>Returns a model-drawn path, or null to let the caller generate one itself.</summary>
    public async Task<IReadOnlyList<PathPoint>?> TryGetAsync(
        int startX, int startY, int endX, int endY, CancellationToken cancellationToken = default)
    {
        if (Suspended) return null;
        var distance = Math.Sqrt(Math.Pow(endX - startX, 2) + Math.Pow(endY - startY, 2));
        if (distance < MinimumDistance) return null;

        try
        {
            var body = JsonSerializer.Serialize(new { startX, startY, endX, endY });
            using var content = new StringContent(body, Encoding.UTF8, "application/json");
            using var response = await _http.PostAsync("trajectory", content, cancellationToken).ConfigureAwait(false);
            if (!response.IsSuccessStatusCode)
                throw new InvalidOperationException($"HTTP {(int)response.StatusCode}");
            var json = await response.Content.ReadAsStringAsync(cancellationToken).ConfigureAwait(false);
            var points = Parse(json);
            _consecutiveFailures = 0;
            LastError = null;
            return points;
        }
        catch (OperationCanceledException) when (cancellationToken.IsCancellationRequested)
        {
            throw;
        }
        catch (Exception ex)
        {
            LastError = ex.Message;
            if (++_consecutiveFailures >= 3)
            {
                _consecutiveFailures = 0;
                _suspendedUntil = DateTime.UtcNow + SuspendAfterFailure;
            }
            return null;
        }
    }

    private static List<PathPoint> Parse(string json)
    {
        using var document = JsonDocument.Parse(json);
        if (!document.RootElement.TryGetProperty("points", out var array) || array.ValueKind != JsonValueKind.Array)
            throw new InvalidOperationException("轨迹服务返回缺少 points 数组。");
        var count = array.GetArrayLength();
        if (count is < 2 or > 4000) throw new InvalidOperationException($"轨迹点数异常：{count}。");

        var points = new List<PathPoint>(count);
        foreach (var item in array.EnumerateArray())
        {
            var x = item.GetProperty("x").GetDouble();
            var y = item.GetProperty("y").GetDouble();
            var delay = item.TryGetProperty("delay", out var d) ? d.GetDouble()
                : item.TryGetProperty("t", out var t) ? t.GetDouble() : 8.0;
            if (!double.IsFinite(x) || !double.IsFinite(y) || !double.IsFinite(delay))
                throw new InvalidOperationException("轨迹点包含非法数值。");
            points.Add(new PathPoint((int)Math.Round(x), (int)Math.Round(y), delay.Clamp(0, 1500)));
        }
        return points;
    }

    public void Dispose() => _http.Dispose();
}

/// <summary>
/// Built-in trajectory generator, used when the MIME service is absent and for short hops.
/// It reproduces the three things that make recorded movement look human: a minimum-jerk speed
/// profile, a slight bow off the straight line plus low-pass hand tremor, and frames of exact
/// zero displacement (stalls) at the direction change. It is a shape approximation, not the
/// model — the model stays the better source and is preferred whenever it is reachable.
/// </summary>
public static class HumanMousePath
{
    public static List<PathPoint> Generate(int startX, int startY, int endX, int endY, Random? random = null)
    {
        var rng = random ?? Random.Shared;
        var points = new List<PathPoint>(80);
        var dx = (double)endX - startX;
        var dy = (double)endY - startY;
        var distance = Math.Sqrt(dx * dx + dy * dy);

        if (distance < 1.0)
        {
            points.Add(new PathPoint(endX, endY, HumanTiming.Lognormal(rng, 46, 0.38).Clamp(12, 220)));
            return points;
        }

        // Fitts' index of difficulty sets the movement time; the spread is multiplicative,
        // because human movement time is closer to lognormal than to normal.
        var index = Math.Log2(distance / 16.0 + 1.0);
        var duration = (92 + 116 * index) * Math.Exp(0.17 * HumanTiming.Gaussian(rng));
        duration = duration.Clamp(80, 950);

        var corrections = distance switch
        {
            > 700 => HumanTiming.Chance(rng, 0.9) ? 1 : 0,
            > 260 => HumanTiming.Chance(rng, 0.65) ? 1 : 0,
            > 90 => HumanTiming.Chance(rng, 0.3) ? 1 : 0,
            _ => 0
        };

        // A corrective submovement means the primary one overshoots (or falls short) on purpose.
        var primaryRatio = corrections > 0 ? 1 + 0.012 + 0.033 * rng.NextDouble() : 1 - 0.010 * rng.NextDouble();
        var primaryX = startX + dx * primaryRatio;
        var primaryY = startY + dy * primaryRatio;
        var primaryDuration = corrections > 0 ? duration * (0.72 + 0.1 * rng.NextDouble()) : duration;

        AppendArc(points, startX, startY, primaryX, primaryY, primaryDuration, rng,
            bow: distance * (0.006 + 0.028 * rng.NextDouble()) * (rng.NextDouble() < 0.5 ? -1 : 1),
            stallProbability: 0.45);

        if (corrections > 0)
        {
            var last = points[^1];
            var settle = HumanTiming.Lognormal(rng, 62, 0.42).Clamp(24, 190);
            points.Add(last with { DelayMs = settle });

            AppendArc(points, primaryX, primaryY, endX, endY,
                duration * (0.16 + 0.12 * rng.NextDouble()), rng,
                bow: Math.Max(0.6, (primaryX - endX) * 0.05), stallProbability: 0.2);
        }

        var final = points[^1];
        points[^1] = new PathPoint(endX, endY, final.DelayMs);
        return points;
    }

    private static void AppendArc(List<PathPoint> points, double fromX, double fromY, double toX, double toY,
        double duration, Random rng, double bow, double stallProbability)
    {
        var steps = Math.Max(4, (int)Math.Round(duration / 8.0));  // 125 Hz, the rate mice report at
        steps = Math.Min(steps, 220);
        var stepDelay = duration / steps;
        var span = Math.Sqrt((toX - fromX) * (toX - fromX) + (toY - fromY) * (toY - fromY));
        var normalX = span > 0.5 ? -(toY - fromY) / span : 0;
        var normalY = span > 0.5 ? (toX - fromX) / span : 0;

        var stallAt = HumanTiming.Chance(rng, stallProbability)
            ? (int)(steps * (0.32 + 0.36 * rng.NextDouble()))
            : -1;
        var tremor = 0.0;

        for (var i = 1; i <= steps; i++)
        {
            var t = i / (double)steps;
            var s = t * t * t * (10 + t * (-15 + 6 * t));   // minimum-jerk position profile
            tremor = tremor * 0.86 + HumanTiming.Normal(rng, 0, 0.42) * 0.6;

            var offset = bow * Math.Sin(Math.PI * t) + tremor;
            var x = fromX + (toX - fromX) * s + normalX * offset;
            var y = fromY + (toY - fromY) * s + normalY * offset;

            var delay = stepDelay * Math.Exp(0.13 * HumanTiming.Gaussian(rng));
            delay = delay.Clamp(Math.Min(4.6, stepDelay), Math.Max(4.6, stepDelay * 3.2));

            var px = (int)Math.Round(x);
            var py = (int)Math.Round(y);
            points.Add(new PathPoint(px, py, delay));

            if (i == stallAt)
                points.Add(new PathPoint(px, py, HumanTiming.Normal(rng, 11, 4.5).Clamp(5, 34)));
        }
    }
}
