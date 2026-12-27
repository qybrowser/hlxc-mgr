using System.Diagnostics;
using System.Runtime.InteropServices;

namespace HumanInputClient.Services;

/// <summary>
/// Millisecond-grade pacing plus the random distributions human input actually uses.
/// Windows defaults to a 15.6 ms timer tick, which is why a plain Task.Delay replay of a
/// model trajectory collapses every 8 ms step into a 15/16 ms staircase and looks scripted.
/// </summary>
public static class HumanTiming
{
    private const uint TimerResolution = 1;
    private static int _precisionDepth;

    [DllImport("winmm.dll", EntryPoint = "timeBeginPeriod")]
    private static extern uint TimeBeginPeriod(uint period);

    [DllImport("winmm.dll", EntryPoint = "timeEndPeriod")]
    private static extern uint TimeEndPeriod(uint period);

    /// <summary>Raises the timer resolution for as long as the scope lives (nested-safe).</summary>
    public static IDisposable Precision() => new PrecisionScope();

    private sealed class PrecisionScope : IDisposable
    {
        private bool _released;

        public PrecisionScope()
        {
            if (Interlocked.Increment(ref _precisionDepth) == 1) TimeBeginPeriod(TimerResolution);
        }

        public void Dispose()
        {
            if (_released) return;
            _released = true;
            if (Interlocked.Decrement(ref _precisionDepth) == 0) TimeEndPeriod(TimerResolution);
        }
    }

    /// <summary>Sleeps the requested number of milliseconds; the error stays under a millisecond.</summary>
    public static void Hold(double milliseconds)
    {
        if (!double.IsFinite(milliseconds) || milliseconds <= 0) return;
        var clock = Stopwatch.StartNew();
        while (true)
        {
            var remaining = milliseconds - clock.Elapsed.TotalMilliseconds;
            if (remaining <= 0) return;
            if (remaining > 1.6)
            {
                var sleep = (int)Math.Floor(remaining - 1.2);
                if (sleep >= 1) Thread.Sleep(sleep);
                else Thread.Yield();
            }
            else
            {
                Thread.SpinWait(120);
            }
        }
    }

    /// <summary>Standard normal sample (Box-Muller, no cache so callers stay stateless).</summary>
    public static double Gaussian(Random rng)
    {
        var u1 = 1.0 - rng.NextDouble();
        var u2 = rng.NextDouble();
        return Math.Sqrt(-2.0 * Math.Log(u1)) * Math.Cos(2.0 * Math.PI * u2);
    }

    public static double Normal(Random rng, double mean, double std)
        => mean + std * Gaussian(rng);

    /// <summary>Lognormal: median times exp(sigma * z). Inter-key and press-hold times are logn.</summary>
    public static double Lognormal(Random rng, double median, double sigma)
        => median * Math.Exp(sigma * Gaussian(rng));

    public static double Clamp(this double value, double min, double max)
        => double.IsNaN(value) ? min : Math.Clamp(value, min, max);

    public static int Clamp(this int value, int min, int max) => Math.Clamp(value, min, max);

    public static bool Chance(Random rng, double probability)
        => probability > 0 && rng.NextDouble() < probability;
}
