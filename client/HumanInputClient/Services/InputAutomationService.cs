using System.Runtime.InteropServices;
using System.Windows;
using System.Windows.Threading;

namespace HumanInputClient.Services;

public enum MouseButtonKind
{
    Left,
    Right,
    Middle
}

/// <summary>Where a move starts, whether the trajectory came from the model, and the samples.</summary>
public readonly record struct MousePlan(int StartX, int StartY, bool FromModel, IReadOnlyList<PathPoint> Points);

/// <summary>
/// Desktop input operations. Coordinates are absolute screen pixels; text is sent to the
/// currently focused control and is never submitted automatically.
///
/// Movement is replayed from a trajectory: the MIME-mouse model when its local service is up,
/// otherwise the built-in generator in <see cref="HumanMousePath"/>. Typing is driven by the
/// HumanTyping state machine ported in <see cref="HumanTypist"/>. Both are replayed on a
/// millisecond clock (<see cref="HumanTiming"/>) instead of the 15.6 ms Windows default.
/// </summary>
public sealed class InputAutomationService
{
    private const uint InputMouse = 0;
    private const uint InputKeyboard = 1;
    private const uint MouseEventLeftDown = 0x0002;
    private const uint MouseEventLeftUp = 0x0004;
    private const uint MouseEventRightDown = 0x0008;
    private const uint MouseEventRightUp = 0x0010;
    private const uint MouseEventMiddleDown = 0x0020;
    private const uint MouseEventMiddleUp = 0x0040;
    private const uint MouseEventWheel = 0x0800;
    private const uint KeyEventUnicode = 0x0004;
    private const uint KeyEventKeyUp = 0x0002;
    private const ushort VirtualKeyBack = 0x08;

    /// <summary>Trajectory source (MIME-mouse service). Null keeps every move on the built-in generator.</summary>
    public MimeTrajectoryClient? TrajectorySource { get; set; }

    /// <summary>When false, only the built-in generator is used — handy for comparisons.</summary>
    public bool UseModelTrajectory { get; set; } = true;

    /// <summary>Keystroke model settings shared by every call that does not pass its own.</summary>
    public TypingOptions Typing { get; } = new();

    public async Task ClickMouseAsync(
        int left,
        int top,
        int width = 1,
        int height = 1,
        MouseButtonKind button = MouseButtonKind.Left,
        CancellationToken cancellationToken = default, Func<bool>? canClick = null,
        IReadOnlyList<PathPoint>? path = null)
    {
        if (width <= 0 || height <= 0)
            throw new ArgumentOutOfRangeException(nameof(width), "Target bounds must have positive width and height.");

        var insetX = Math.Min(8, Math.Max(0, width / 6));
        var insetY = Math.Min(8, Math.Max(0, height / 6));
        var x = Random.Shared.Next(left + insetX, left + width - insetX);
        var y = Random.Shared.Next(top + insetY, top + height - insetY);

        await MoveMouseAsync(x, y, cancellationToken, canClick, path).ConfigureAwait(false);

        // The hand arrives, settles, and only then does the finger go down. Press and release are
        // separate timed events because key-down/key-up duration is one of the first things a
        // detector reads off a click.
        using (HumanTiming.Precision())
        {
            HumanTiming.Hold(HumanTiming.Lognormal(Random.Shared, 92, 0.42).Clamp(28, 420));
            cancellationToken.ThrowIfCancellationRequested();

            if (width > 8 && height > 8 && HumanTiming.Chance(Random.Shared, 0.45))
            {
                // A last one-pixel correction, as if the border was not quite where the eye wanted it.
                NativeMethods.GetCursorPos(out var landed);
                var jitterX = Math.Clamp(landed.X + Random.Shared.Next(-1, 2), left, left + width - 1);
                var jitterY = Math.Clamp(landed.Y + Random.Shared.Next(-1, 2), top, top + height - 1);
                NativeMethods.SetCursorPos(jitterX, jitterY);
                HumanTiming.Hold(HumanTiming.Lognormal(Random.Shared, 34, 0.4).Clamp(12, 120));
                NativeMethods.SetCursorPos(x, y);
                HumanTiming.Hold(HumanTiming.Lognormal(Random.Shared, 18, 0.35).Clamp(8, 70));
            }

            var (down, up) = button switch
            {
                MouseButtonKind.Right => (MouseEventRightDown, MouseEventRightUp),
                MouseButtonKind.Middle => (MouseEventMiddleDown, MouseEventMiddleUp),
                _ => (MouseEventLeftDown, MouseEventLeftUp)
            };

            if (canClick is not null && !canClick()) throw new InvalidOperationException("Target window changed before click.");
            SendMouse(down);
            try
            {
                HumanTiming.Hold(HumanTiming.Lognormal(Random.Shared, 78, 0.33).Clamp(35, 220));
            }
            finally
            {
                SendMouse(up);
            }
        }
    }

    /// <summary>
    /// Moves to a screen point along a human trajectory. Supply <paramref name="path"/> to replay
    /// a trajectory drawn elsewhere; otherwise the MIME service is asked, and the built-in
    /// generator covers the case where it is not running.
    /// </summary>
    public async Task MoveMouseAsync(int targetX, int targetY, CancellationToken cancellationToken = default,
        Func<bool>? canMove = null, IReadOnlyList<PathPoint>? path = null)
    {
        cancellationToken.ThrowIfCancellationRequested();
        var plan = await PlanPathAsync(targetX, targetY, cancellationToken, path).ConfigureAwait(false);
        if (!plan.FromModel)
            HumanTiming.Hold(HumanTiming.Lognormal(Random.Shared, 58, 0.45).Clamp(18, 260));
        await ReplayAsync(plan.Points, targetX, targetY, cancellationToken, canMove).ConfigureAwait(false);
    }

    /// <summary>The trajectory that a move would replay, without touching the cursor.</summary>
    public async Task<MousePlan> PlanPathAsync(int targetX, int targetY,
        CancellationToken cancellationToken = default, IReadOnlyList<PathPoint>? path = null)
    {
        if (!NativeMethods.GetCursorPos(out var start))
            throw new InvalidOperationException("Could not read the current cursor position.");

        if (path is { Count: > 0 }) return new MousePlan(start.X, start.Y, true, path);

        if (UseModelTrajectory && TrajectorySource is { } model)
        {
            var drawn = await model.TryGetAsync(start.X, start.Y, targetX, targetY, cancellationToken)
                .ConfigureAwait(false);
            if (drawn is { Count: > 1 }) return new MousePlan(start.X, start.Y, true, drawn);
        }

        return new MousePlan(start.X, start.Y, false,
            HumanMousePath.Generate(start.X, start.Y, targetX, targetY));
    }

    /// <summary>Replays a trajectory, forcing the final sample onto the requested pixel.</summary>
    private static async Task ReplayAsync(IReadOnlyList<PathPoint> path, int targetX, int targetY,
        CancellationToken cancellationToken, Func<bool>? canMove)
    {
        await Task.Run(() =>
        {
            using var precision = HumanTiming.Precision();
            // Absolute deadlines, not relative sleeps: SendInput/SetCursorPos cost a few tenths of
            // a millisecond each and relative waits would accumulate that drift over 100+ samples.
            var clock = System.Diagnostics.Stopwatch.StartNew();
            var due = 0.0;
            for (var i = 0; i < path.Count; i++)
            {
                cancellationToken.ThrowIfCancellationRequested();
                // Window checks hit GDI and user32; sampling them every step would inject tens of
                // milliseconds into a 300 ms path, so they run on a sparse cadence plus the ends.
                if (canMove is not null && (i % 4 == 0 || i == path.Count - 1) && !canMove())
                    throw new InvalidOperationException("Target window changed during movement.");

                due += path[i].DelayMs;
                HumanTiming.Hold(due - clock.Elapsed.TotalMilliseconds);

                var x = i == path.Count - 1 ? targetX : path[i].X;
                var y = i == path.Count - 1 ? targetY : path[i].Y;
                if (!NativeMethods.SetCursorPos(x, y))
                    throw new InvalidOperationException("Could not move the cursor.");
            }
        }, cancellationToken).ConfigureAwait(false);
    }

    /// <summary>Moves to a screen point and scrolls the wheel in the requested direction.</summary>
    /// <param name="notches">Positive scrolls up; negative scrolls down.</param>
    public async Task ScrollMouseAsync(
        int x,
        int y,
        int notches,
        CancellationToken cancellationToken = default,
        Func<bool>? canScroll = null)
    {
        if (notches == 0) return;
        await MoveMouseAsync(x, y, cancellationToken, canScroll).ConfigureAwait(false);
        using var precision = HumanTiming.Precision();
        HumanTiming.Hold(HumanTiming.Lognormal(Random.Shared, 96, 0.42).Clamp(40, 340));

        var direction = Math.Sign(notches);
        var count = Math.Min(Math.Abs((long)notches), 100);
        for (long i = 0; i < count; i++)
        {
            cancellationToken.ThrowIfCancellationRequested();
            if (canScroll is not null && !canScroll()) throw new InvalidOperationException("Target window changed before scrolling.");
            // Wheel notches vary by a full notch-step: real wheels report 120, but hand-rolled
            // scrolling often lands on 100-140 depending on the device driver.
            var amount = direction * (int)Math.Round(HumanTiming.Normal(Random.Shared, 120, 9).Clamp(60, 190));
            SendMouse(MouseEventWheel, unchecked((uint)amount));
            HumanTiming.Hold(HumanTiming.Lognormal(Random.Shared, 68, 0.4).Clamp(24, 320));
        }
    }

    public async Task DragTextAsync(int x, int y, int endX, int endY, CancellationToken cancellation,
                                    Func<bool> valid, bool selectLink)
    {
        await MoveMouseAsync(x, y, cancellation, valid).ConfigureAwait(false);
        cancellation.ThrowIfCancellationRequested();
        if (!valid()) throw new InvalidOperationException("Target window changed before dragging.");
        if (selectLink) SendModifier(0x12, false);
        try
        {
            HumanTiming.Hold(HumanTiming.Lognormal(Random.Shared, 70, 0.4).Clamp(25, 240));
            SendMouse(MouseEventLeftDown);
            try { await MoveMouseAsync(endX, endY, cancellation, valid); }
            finally
            {
                HumanTiming.Hold(HumanTiming.Lognormal(Random.Shared, 60, 0.4).Clamp(20, 200));
                SendMouse(MouseEventLeftUp);
            }
        }
        finally
        {
            if (selectLink) SendModifier(0x12, true);
        }
    }

    public void PressKey(ushort key, ushort modifier, CancellationToken cancellation, Func<bool> valid)
    {
        cancellation.ThrowIfCancellationRequested();
        if (!valid()) throw new InvalidOperationException("Target window changed before keyboard input.");
        using var precision = HumanTiming.Precision();
        var inputs = new List<Input>();
        if (modifier != 0) inputs.Add(CreateKey(modifier, 0));
        inputs.Add(CreateKey(key, 0));
        inputs.Add(CreateKey(key, KeyEventKeyUp));
        if (modifier != 0) inputs.Add(CreateKey(modifier, KeyEventKeyUp));
        if (NativeMethods.SendInput((uint)inputs.Count, inputs.ToArray(), Marshal.SizeOf<Input>()) != inputs.Count)
            throw new InvalidOperationException("Windows rejected the keyboard shortcut.");
    }

    private static Input CreateKey(ushort code, uint flags) => new()
    {
        Type = InputKeyboard,
        Data = new InputUnion { Keyboard = new KeyboardInput { VirtualKey = code, Flags = flags } }
    };

    private static void SendModifier(ushort key, bool release)
    {
        if (NativeMethods.SendInput(1, [CreateKey(key, release ? KeyEventKeyUp : 0)], Marshal.SizeOf<Input>()) != 1)
            throw new InvalidOperationException("Windows rejected the keyboard modifier.");
    }

    /// <summary>Keystroke schedule for a string, without sending anything.</summary>
    public IReadOnlyList<TypingOp> PlanTyping(string text, TypingOptions? options = null)
        => HumanTypist.Plan(text, options ?? Typing);

    /// <summary>
    /// Types a string using the HumanTyping keystroke model: per-character intervals from the
    /// requested WPM with word, bigram and key-distance modulation, occasional neighbour-key
    /// typos and the backspace that corrects them, key-down/key-up duration separated in time.
    /// When useClipboard is true and text is null/empty the clipboard text is typed instead.
    /// </summary>
    public async Task TypeTextAsync(
        string? text = null,
        bool useClipboard = false,
        CancellationToken cancellationToken = default, Func<bool>? canType = null,
        TypingOptions? options = null)
    {
        var value = useClipboard && string.IsNullOrEmpty(text) ? ReadClipboardText() : text ?? string.Empty;
        if (value.Length == 0) return;

        var plan = HumanTypist.Plan(value, options ?? Typing);
        await Task.Run(() =>
        {
            using var precision = HumanTiming.Precision();
            var clock = System.Diagnostics.Stopwatch.StartNew();
            var due = 0.0;
            for (var i = 0; i < plan.Count; i++)
            {
                cancellationToken.ThrowIfCancellationRequested();
                if (canType is not null && (i % 4 == 0 || i == plan.Count - 1) && !canType())
                    throw new InvalidOperationException("Target window changed before typing.");

                var op = plan[i];
                due += op.DelayMs;
                HumanTiming.Hold(due - clock.Elapsed.TotalMilliseconds);

                // Key-down to key-up is a third of the way between two keystrokes, never longer.
                var hold = HumanTiming.Lognormal(Random.Shared, 58, 0.3).Clamp(20, 115);
                hold = Math.Min(hold, Math.Max(12, op.DelayMs * 0.72));

                if (op.Kind == TypingOpKind.Backspace)
                {
                    SendVirtualKey(VirtualKeyBack, down: true);
                    HumanTiming.Hold(hold);
                    SendVirtualKey(VirtualKeyBack, down: false);
                }
                else
                {
                    SendUnicodeCharacter(op.Text[0], down: true);
                    HumanTiming.Hold(hold);
                    SendUnicodeCharacter(op.Text[0], down: false);
                }
            }
        }, cancellationToken).ConfigureAwait(false);
    }

    private static string ReadClipboardText()
    {
        var dispatcher = Application.Current?.Dispatcher;
        if (dispatcher is { HasShutdownStarted: false } && !dispatcher.CheckAccess())
            return dispatcher.Invoke(Clipboard.GetText, DispatcherPriority.Send);
        return Clipboard.GetText();
    }

    private static void SendMouse(uint flags, uint mouseData = 0)
    {
        var input = new Input
        {
            Type = InputMouse,
            Data = new InputUnion
            {
                Mouse = new MouseInput { MouseData = mouseData, Flags = flags }
            }
        };
        if (NativeMethods.SendInput(1, [input], Marshal.SizeOf<Input>()) != 1)
            throw new InvalidOperationException("Windows rejected the mouse input event.");
    }

    private static void SendUnicodeCharacter(char character, bool down)
    {
        var input = new Input
        {
            Type = InputKeyboard,
            Data = new InputUnion
            {
                Keyboard = new KeyboardInput
                {
                    Scan = character,
                    Flags = KeyEventUnicode | (down ? 0 : KeyEventKeyUp)
                }
            }
        };
        if (NativeMethods.SendInput(1, [input], Marshal.SizeOf<Input>()) != 1)
            throw new InvalidOperationException("Windows rejected the keyboard input event.");
    }

    private static void SendVirtualKey(ushort virtualKey, bool down)
    {
        var input = new Input
        {
            Type = InputKeyboard,
            Data = new InputUnion
            {
                Keyboard = new KeyboardInput { VirtualKey = virtualKey, Flags = down ? 0 : KeyEventKeyUp }
            }
        };
        if (NativeMethods.SendInput(1, [input], Marshal.SizeOf<Input>()) != 1)
            throw new InvalidOperationException("Windows rejected the keyboard input event.");
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct Input
    {
        public uint Type;
        public InputUnion Data;
    }

    [StructLayout(LayoutKind.Explicit)]
    private struct InputUnion
    {
        [FieldOffset(0)] public MouseInput Mouse;
        [FieldOffset(0)] public KeyboardInput Keyboard;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct MouseInput
    {
        public int X;
        public int Y;
        public uint MouseData;
        public uint Flags;
        public uint Time;
        public IntPtr ExtraInfo;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct KeyboardInput
    {
        public ushort VirtualKey;
        public ushort Scan;
        public uint Flags;
        public uint Time;
        public IntPtr ExtraInfo;
    }

    private static class NativeMethods
    {
        [DllImport("user32.dll", SetLastError = true)]
        [return: MarshalAs(UnmanagedType.Bool)]
        internal static extern bool GetCursorPos(out Point point);

        [DllImport("user32.dll", SetLastError = true)]
        [return: MarshalAs(UnmanagedType.Bool)]
        internal static extern bool SetCursorPos(int x, int y);

        [DllImport("user32.dll", SetLastError = true)]
        internal static extern uint SendInput(uint inputCount, [In] Input[] inputs, int inputSize);
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct Point
    {
        public int X;
        public int Y;
    }
}
