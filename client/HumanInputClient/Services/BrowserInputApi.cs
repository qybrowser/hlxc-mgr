using System.Collections.Concurrent;
using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;
using System.IO;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Media.Imaging;

namespace HumanInputClient.Services;

public sealed partial class LocalApiServer
{
    private record BrowserInputArgs(string Token, double X, double Y, double Scale, string Text = "",
        double EndX = 0, double EndY = 0, int Width = 0, int Height = 0, int Notches = 0, string Shortcut = "",
        bool SelectLink = false, bool Calibrated = false, double AnchorAX = 0, double AnchorAY = 0,
        double AnchorBX = 0, double AnchorBY = 0, PathSample[]? Path = null, double? Wpm = null,
        double? ErrorRate = null, bool? AllowTypos = null, int? Seed = null, bool DirectMove = false);
    private static readonly Regex BrowserToken = new("\\A[a-f0-9]{32}\\z");
    private static readonly Regex ShopOrderNumber = new("\\A[0-9]{6}-[0-9]{10,25}\\z");
    private const int ClipboardCannotOpen = unchecked((int)0x800401D0);
    private readonly ConcurrentDictionary<string, long> _cancelledBrowserInputs = new();
    private string? _activeBrowserInputToken;

    private bool InputCancelled(string token) =>
        _cancelledBrowserInputs.TryGetValue(token, out var deadline) && deadline > Environment.TickCount64;

    private void CancelInput(HttpRequest request)
    {
        if (request.Body.Length > 0)
        {
            using var json = JsonDocument.Parse(request.Body);
            if (json.RootElement.ValueKind == JsonValueKind.Object
                && json.RootElement.TryGetProperty("token", out var value))
            {
                var token = value.ValueKind == JsonValueKind.String ? value.GetString() : null;
                if (token is null || !BrowserToken.IsMatch(token)) throw new ApiRequestException("Invalid browser input token.");
                var now = Environment.TickCount64;
                foreach (var item in _cancelledBrowserInputs)
                    if (item.Value <= now) _cancelledBrowserInputs.TryRemove(item.Key, out _);
                _cancelledBrowserInputs[token] = now + 120_000;
                if (Volatile.Read(ref _activeBrowserInputToken) != token) return;
            }
        }
        try { Volatile.Read(ref _activeInputCancel)?.Cancel(); } catch (ObjectDisposedException) { }
    }

    private async Task<object> ExecuteBrowserInputAsync(HttpRequest request, CancellationToken cancellation)
    {
        var args = JsonSerializer.Deserialize<BrowserInputArgs>(request.Body, JsonOptions);
        if (args is null || args.Token is null || !BrowserToken.IsMatch(args.Token)
            || !double.IsFinite(args.Scale) || args.Scale < .5 || args.Scale > 5)
            throw new ApiRequestException("Invalid browser target.");
        if (InputCancelled(args.Token)) throw new ApiRequestException("Browser input was cancelled.");
        if (request.Path is "/managed/browser/focus" or "/managed/browser/copy-order")
        {
            var focusMarker = $"[PDD-FOCUS-{args.Token}]";
            WindowActivationService.ActivateTaggedBrowserWindow(focusMarker);
            if (request.Path.EndsWith("/copy-order", StringComparison.Ordinal))
            {
                if (!ShopOrderNumber.IsMatch(args.Text))
                    throw new ApiRequestException("Invalid shop order number.");
                bool StillForeground()
                {
                    var activeTitle = new StringBuilder(512);
                    return !InputCancelled(args.Token)
                        && GetWindowTextW(GetForegroundWindow(), activeTitle, activeTitle.Capacity) > 0
                        && activeTitle.ToString().Contains(focusMarker, StringComparison.Ordinal);
                }
                for (var attempt = 0; ; attempt++)
                {
                    try
                    {
                        await Application.Current.Dispatcher.InvokeAsync(() =>
                        {
                            cancellation.ThrowIfCancellationRequested();
                            EnsureTarget(StillForeground());
                            Clipboard.SetText(args.Text);
                        });
                        break;
                    }
                    catch (ExternalException error) when (error.HResult == ClipboardCannotOpen && attempt < 4)
                    {
                        await Task.Delay(150 * (attempt + 1), cancellation);
                    }
                }
                if (args.Shortcut == "restore_page_focus")
                    _input.PressKey(0x1B, 0, cancellation, StillForeground);
            }
            return new { ok = true };
        }

        var window = GetForegroundWindow();
        _ = GetWindowThreadProcessId(window, out var owner);
        if (owner == 0) throw new ApiRequestException("No foreground browser window.");
        using var ownerProcess = Process.GetProcessById((int)owner);
        if (!WindowActivationService.IsSupportedBrowser(ownerProcess.ProcessName))
            throw new ApiRequestException("Target browser is not the foreground application.");

        var frame = CurrentFrame((int)owner);
        if (request.Path == "/managed/browser/calibrate") return CalibrateBrowser(args, frame);
        Calibration? calibrated = null;
        if (args.Calibrated && !_browserCalibrations.TryGetValue(args.Token, out calibrated))
            throw new ApiRequestException("Firefox viewport calibration is missing.");
        if (!double.IsFinite(args.X) || !double.IsFinite(args.Y)
            || Math.Abs(args.X) > 100_000 || Math.Abs(args.Y) > 100_000)
            throw new ApiRequestException("Invalid browser point.");
        var point = new NativePoint { X = calibrated?.X(args.X) ?? (int)Math.Round(args.X),
            Y = calibrated?.Y(args.Y) ?? (int)Math.Round(args.Y) };
        IReadOnlyList<PathPoint>? MovePath() => args.DirectMove
            ? [new PathPoint(point.X, point.Y, 0)] : ToPath(args.Path);
        var marker = $"[HLXC-{args.Token}]";
        bool InWindow(NativePoint position) =>
            position.X >= frame.Left && position.X < frame.Left + frame.Width
            && position.Y >= frame.Top && position.Y < frame.Top + frame.Height
            && GetAncestor(WindowFromPoint(position), 2) == frame.Window;
        bool Valid()
        {
            try
            {
                if (frame != CurrentFrame(frame.Pid) with { Created = frame.Created }) return false;
                if (!InWindow(point)) return false;
                if (calibrated is not null) return CalibrationVisible(calibrated);
                var dpi = GetDpiForWindow(frame.Window);
                if (dpi == 0 || Math.Abs(args.Scale - dpi / 96d) > 0.02) return false;
                var title = new StringBuilder(512);
                return GetWindowTextW(frame.Window, title, title.Capacity) > 0
                    && title.ToString().Contains(marker, StringComparison.Ordinal);
            }
            catch { return false; }
        }

        using var inputCancellation = CancellationTokenSource.CreateLinkedTokenSource(cancellation);
        Interlocked.Exchange(ref _activeInputCancel, inputCancellation);
        Volatile.Write(ref _activeBrowserInputToken, args.Token);
        var token = inputCancellation.Token;
        try
        {
            if (InputCancelled(args.Token)) throw new ApiRequestException("Browser input was cancelled.");
            if (request.Path is "/managed/browser/move" or "/managed/browser/type" or "/managed/browser/scroll"
                or "/managed/browser/shortcut" or "/managed/browser/screenshot" or "/managed/browser/drag")
                for (var attempt = 0; attempt < 8 && !Valid(); attempt++)
                    await Task.Delay(50, token);

            if (request.Path == "/managed/browser/move")
            {
                EnsureTarget(Valid());
                await _input.MoveMouseAsync(point.X, point.Y, token, Valid, MovePath());
            }
            else if (request.Path is "/managed/browser/click" or "/managed/browser/middle" or "/managed/browser/upload")
            {
                bool CanClick() => Valid() && GetCursorPos(out var cursor)
                    && cursor.X == point.X && cursor.Y == point.Y;
                EnsureTarget(CanClick());
                var button = request.Path.EndsWith("/middle", StringComparison.Ordinal) ? MouseButtonKind.Middle : MouseButtonKind.Left;
                await _input.ClickMouseAsync(point.X, point.Y, 1, 1, button, token, CanClick, MovePath());
                if (request.Path.EndsWith("/upload", StringComparison.Ordinal))
                    await UploadEvidenceAsync(frame.Window, args.Text, token);
            }
            else if (request.Path == "/managed/browser/type")
            {
                if (string.IsNullOrEmpty(args.Text) || args.Text.Length > 1000 || args.Text.Any(char.IsControl))
                    throw new ApiRequestException("Invalid browser input text.");
                EnsureTarget(Valid());
                var options = new TypeRequest(args.Text, false, args.Wpm, args.ErrorRate, args.AllowTypos, args.Seed)
                    .ToOptions(_input.Typing);
                await _input.TypeTextAsync(args.Text, false, token, Valid, options);
            }
            else if (request.Path == "/managed/browser/scroll")
            {
                if (args.Notches is 0 or < -12 or > 12) throw new ApiRequestException("Invalid wheel movement.");
                EnsureTarget(Valid());
                await _input.ScrollMouseAsync(point.X, point.Y, args.Notches, token, Valid);
            }
            else if (request.Path == "/managed/browser/drag")
            {
                var end = new NativePoint { X = calibrated?.X(args.EndX) ?? (int)Math.Round(args.EndX),
                    Y = calibrated?.Y(args.EndY) ?? (int)Math.Round(args.EndY) };
                EnsureTarget(Valid() && InWindow(end) && Math.Abs((long)end.X - point.X) <= 1200
                    && Math.Abs((long)end.Y - point.Y) <= 100);
                await _input.DragTextAsync(point.X, point.Y, end.X, end.Y, token, Valid, args.SelectLink);
            }
            else if (request.Path == "/managed/browser/shortcut")
            {
                var (key, modifier) = args.Shortcut switch
                {
                    "copy" => (0x43, 0x11),
                    "paste" => (0x56, 0x11),
                    "select_all" => (0x41, 0x11),
                    _ => throw new ApiRequestException("Unknown browser keyboard shortcut.")
                };
                _input.PressKey((ushort)key, (ushort)modifier, token, Valid);
            }
            else if (request.Path == "/managed/browser/screenshot")
            {
                EnsureTarget(Valid());
                var width = (int)Math.Floor(args.Width * (calibrated?.ScaleX ?? 1));
                var height = (int)Math.Floor(args.Height * (calibrated?.ScaleY ?? 1));
                var right = (long)point.X + width - 1;
                var bottom = (long)point.Y + height - 1;
                if (width is < 32 or > 7680 || height is < 32 or > 4320
                    || right >= (long)frame.Left + frame.Width || bottom >= (long)frame.Top + frame.Height)
                    throw new ApiRequestException("Invalid browser screenshot bounds.");
                var source = Capture(frame with { Left = point.X, Top = point.Y, Width = width, Height = height });
                EnsureTarget(Valid());
                using var buffer = new MemoryStream();
                var encoder = new JpegBitmapEncoder { QualityLevel = 88 };
                encoder.Frames.Add(BitmapFrame.Create(source));
                encoder.Save(buffer);
                return new { ok = true, image = Convert.ToBase64String(buffer.ToArray()) };
            }
            else throw new ApiRequestException("Unknown browser operation.");
            return new { ok = true };
        }
        finally
        {
            Volatile.Write(ref _activeBrowserInputToken, null);
            Interlocked.Exchange(ref _activeInputCancel, null);
        }
    }

    private async Task UploadEvidenceAsync(IntPtr browser, string path, CancellationToken cancellation)
    {
        if (path.Length > 500 || !Path.IsPathFullyQualified(path)
            || !string.Equals(Path.GetExtension(path), ".jpg", StringComparison.OrdinalIgnoreCase) || !File.Exists(path))
            throw new ApiRequestException("The generated evidence file is unavailable.");
        IntPtr dialog = IntPtr.Zero;
        for (var attempt = 0; attempt < 30; attempt++)
        {
            cancellation.ThrowIfCancellationRequested();
            var foreground = GetForegroundWindow();
            var windowClass = new StringBuilder(64);
            if (foreground != browser && GetAncestor(foreground, 3) == browser
                && GetClassNameW(foreground, windowClass, windowClass.Capacity) > 0 && windowClass.ToString() == "#32770")
            {
                dialog = foreground;
                break;
            }
            await Task.Delay(150, cancellation);
        }
        if (dialog == IntPtr.Zero) throw new ApiRequestException("Firefox's file picker did not open.");
        bool IsPicker() => GetForegroundWindow() == dialog && GetAncestor(dialog, 3) == browser;
        try
        {
            // The common dialog replaces initial child controls while loading the Explorer view.
            await Task.Delay(2200, cancellation);
            var edit = await EnterEvidencePathAsync(dialog, path, IsPicker, cancellation);
            bool HasEvidencePath() => IsPicker() && IsChild(dialog, edit) && FileNameEquals(edit, path);
            var open = GetDlgItem(dialog, 1);
            if (open == IntPtr.Zero || !IsWindowEnabled(open) || !GetWindowRect(open, out var box))
                throw new ApiRequestException("The native Open button was not available.");
            var buttonPoint = new NativePoint { X = (box.Left + box.Right) / 2, Y = (box.Top + box.Bottom) / 2 };
            bool CanOpen() => HasEvidencePath() && IsWindowEnabled(open)
                && (WindowFromPoint(buttonPoint) == open || IsChild(open, WindowFromPoint(buttonPoint)));
            if (CanOpen())
            {
                await _input.ClickMouseAsync(buttonPoint.X, buttonPoint.Y, 1, 1, MouseButtonKind.Left, cancellation, CanOpen);
            }
            else
            {
                cancellation.ThrowIfCancellationRequested();
                if (!HasEvidencePath() || !IsWindowEnabled(open)
                    || AutomationElement.FromHandle(open) is not { } nativeButton
                    || !nativeButton.TryGetCurrentPattern(InvokePattern.Pattern, out var openPattern)
                    || openPattern is not InvokePattern invoke)
                    throw new ApiRequestException("The Firefox file picker Open button was not safely reachable.");
                invoke.Invoke();
            }
            for (var attempt = 0; attempt < 35 && IsWindow(dialog); attempt++)
                await Task.Delay(100, cancellation);
            if (IsWindow(dialog)) throw new ApiRequestException("Firefox did not accept the selected evidence file.");
        }
        finally
        {
            if (IsPicker())
            {
                try { _input.PressKey(0x1B, 0, CancellationToken.None, IsPicker); }
                catch (InvalidOperationException) { }
            }
        }
    }

    private async Task<IntPtr> EnterEvidencePathAsync(IntPtr dialog, string path, Func<bool> isPicker,
        CancellationToken cancellation)
    {
        for (var attempt = 0; attempt < 3; attempt++)
        {
            cancellation.ThrowIfCancellationRequested();
            EnsureTarget(isPicker());
            var edit = FileNameEdit(dialog);
            if (edit == IntPtr.Zero)
            {
                _input.PressKey(0x4E, 0x12, cancellation, isPicker);
                for (var poll = 0; poll < 6 && edit == IntPtr.Zero; poll++)
                {
                    await Task.Delay(100, cancellation);
                    EnsureTarget(isPicker());
                    edit = FocusedFileName(dialog);
                }
            }
            if (edit == IntPtr.Zero || !isPicker() || !IsChild(dialog, edit)) continue;

            SendWindowText(edit, 0x000C, UIntPtr.Zero, path, 0x0002, 300, out _);
            for (var poll = 0; poll < 8; poll++)
            {
                await Task.Delay(100, cancellation);
                EnsureTarget(isPicker());
                if (!IsChild(dialog, edit)) break;
                if (!FileNameEquals(edit, path)) continue;
                await Task.Delay(150, cancellation);
                if (isPicker() && IsChild(dialog, edit) && FileNameEquals(edit, path)) return edit;
                break;
            }
        }
        throw new ApiRequestException("Firefox 文件选择框未能稳定保留凭证路径，未确认上传。");
    }

    private static bool FileNameEquals(IntPtr edit, string path)
    {
        var buffer = new StringBuilder(512);
        return ReadWindowText(edit, 0x000D, (UIntPtr)buffer.Capacity, buffer, 0x0002, 250, out _) != IntPtr.Zero
            && string.Equals(path, buffer.ToString().Trim().Trim('"'), StringComparison.OrdinalIgnoreCase);
    }

    private static IntPtr FocusedFileName(IntPtr dialog)
    {
        var thread = GetWindowThreadProcessId(dialog, out _);
        var info = new GuiThreadInfo { Size = Marshal.SizeOf<GuiThreadInfo>() };
        if (thread == 0 || !GetGUIThreadInfo(thread, ref info) || !IsChild(dialog, info.Focus)) return IntPtr.Zero;
        var fileName = GetDlgItem(dialog, 0x047C); // Explorer common dialog file-name combo
        if (fileName == IntPtr.Zero) fileName = GetDlgItem(dialog, 0x0480); // classic file-name edit
        if (fileName != IntPtr.Zero && info.Focus != fileName && !IsChild(fileName, info.Focus)) return IntPtr.Zero;
        var name = new StringBuilder(64);
        return GetClassNameW(info.Focus, name, name.Capacity) > 0 && name.ToString() == "Edit" ? info.Focus : IntPtr.Zero;
    }

    private static IntPtr FileNameEdit(IntPtr dialog)
    {
        var combo = GetDlgItem(dialog, 0x047C); // Explorer file-name combo
        if (combo != IntPtr.Zero)
        {
            var edit = FindWindowExW(combo, IntPtr.Zero, "Edit", null);
            if (edit != IntPtr.Zero) return edit;
            var innerCombo = FindWindowExW(combo, IntPtr.Zero, "ComboBox", null);
            if (innerCombo != IntPtr.Zero)
                return FindWindowExW(innerCombo, IntPtr.Zero, "Edit", null);
        }
        var classicEdit = GetDlgItem(dialog, 0x0480);
        var name = new StringBuilder(64);
        return classicEdit != IntPtr.Zero && GetClassNameW(classicEdit, name, name.Capacity) > 0
            && name.ToString() == "Edit" ? classicEdit : IntPtr.Zero;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct GuiThreadInfo
    {
        public int Size;
        public uint Flags;
        public IntPtr Active, Focus, Capture, MenuOwner, MoveSize, Caret;
        public NativeRect CaretBounds;
    }

    private static void EnsureTarget(bool valid)
    {
        if (!valid)
            throw new ApiRequestException("The Firefox target changed or its coordinate scale could not be verified.");
    }

    [DllImport("user32.dll")] private static extern uint GetDpiForWindow(IntPtr window);
    [DllImport("user32.dll")] private static extern IntPtr GetAncestor(IntPtr window, uint flags);
    [DllImport("user32.dll")] private static extern IntPtr WindowFromPoint(NativePoint point);
    [DllImport("user32.dll")] private static extern bool GetCursorPos(out NativePoint point);
    [DllImport("user32.dll", CharSet = CharSet.Unicode, ExactSpelling = true)]
    private static extern int GetWindowTextW(IntPtr window, StringBuilder text, int maxLength);
    [DllImport("user32.dll", CharSet = CharSet.Unicode, ExactSpelling = true)]
    private static extern int GetClassNameW(IntPtr window, StringBuilder text, int maxLength);
    [DllImport("user32.dll")] private static extern bool GetGUIThreadInfo(uint threadId, ref GuiThreadInfo info);
    [DllImport("user32.dll")] private static extern bool IsChild(IntPtr parent, IntPtr child);
    [DllImport("user32.dll")] private static extern bool IsWindow(IntPtr window);
    [DllImport("user32.dll")] private static extern IntPtr GetDlgItem(IntPtr window, int controlId);
    [DllImport("user32.dll", CharSet = CharSet.Unicode, ExactSpelling = true)]
    private static extern IntPtr FindWindowExW(IntPtr parent, IntPtr previous, string className, string? windowName);
    [DllImport("user32.dll")] private static extern bool IsWindowEnabled(IntPtr window);
    [DllImport("user32.dll")] private static extern bool GetWindowRect(IntPtr window, out NativeRect bounds);
    [DllImport("user32.dll", EntryPoint = "SendMessageTimeoutW", CharSet = CharSet.Unicode, ExactSpelling = true)]
    private static extern IntPtr SendWindowText(IntPtr window, uint message, UIntPtr wParam,
        string value, uint flags, uint timeout, out UIntPtr result);
    [DllImport("user32.dll", EntryPoint = "SendMessageTimeoutW", CharSet = CharSet.Unicode, ExactSpelling = true)]
    private static extern IntPtr ReadWindowText(IntPtr window, uint message, UIntPtr capacity,
        StringBuilder value, uint flags, uint timeout, out UIntPtr result);
}
