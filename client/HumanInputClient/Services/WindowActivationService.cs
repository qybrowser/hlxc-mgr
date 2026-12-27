using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Text;

namespace HumanInputClient.Services;

/// <summary>Restores and foregrounds a visible top-level window owned by a target process.</summary>
internal static class WindowActivationService
{
    private const int SwRestore = 9;
    private const uint GwOwner = 4;

    public static void ActivateProcessWindow(int processId)
    {
        if (processId <= 0) throw new ArgumentOutOfRangeException(nameof(processId));

        using var process = Process.GetProcessById(processId);
        var window = process.MainWindowHandle;
        if (window == IntPtr.Zero || !IsWindowVisible(window))
        {
            window = FindVisibleWindow(processId);
        }
        if (window == IntPtr.Zero)
            throw new InvalidOperationException($"No visible browser window was found for PID {processId}.");

        ActivateWindow(window);
    }

    public static void ActivateTaggedBrowserWindow(string marker)
    {
        var deadline = Stopwatch.StartNew();
        while (deadline.ElapsedMilliseconds < 900)
        {
            var window = FindTaggedBrowserWindow(marker);
            if (window != IntPtr.Zero)
            {
                ActivateWindow(window);
                return;
            }
            Thread.Sleep(45);
        }
        throw new InvalidOperationException("未找到唯一带任务标识的 Firefox 窗口。");
    }

    internal static bool IsSupportedBrowser(string processName) =>
        processName.ToLowerInvariant() is "firefox" or "qybrowser" or "mlbrowser" or "chrome" or "chromium" or "msedge";

    private static IntPtr FindTaggedBrowserWindow(string marker)
    {
        var matches = new List<IntPtr>();
        EnumWindows((window, _) =>
        {
            if (!IsWindowVisible(window) || GetWindow(window, GwOwner) != IntPtr.Zero) return true;
            var title = new StringBuilder(512);
            if (GetWindowTextW(window, title, title.Capacity) == 0
                || !title.ToString().Contains(marker, StringComparison.Ordinal)) return true;
            GetWindowThreadProcessId(window, out var owner);
            try
            {
                using var process = Process.GetProcessById((int)owner);
                if (IsSupportedBrowser(process.ProcessName))
                    matches.Add(window);
            }
            catch (ArgumentException) { }
            return true;
        }, IntPtr.Zero);
        return matches.Count == 1 ? matches[0] : IntPtr.Zero;
    }

    private static void ActivateWindow(IntPtr window)
    {
        if (GetForegroundWindow() == window) return;
        if (IsIconic(window)) ShowWindowAsync(window, SwRestore);
        var foreground = GetForegroundWindow();
        var currentThread = GetCurrentThreadId();
        var foregroundThread = foreground == IntPtr.Zero ? 0 : GetWindowThreadProcessId(foreground, out _);
        PeekMessageW(out _, IntPtr.Zero, 0, 0, 0);
        var attached = foregroundThread != 0 && foregroundThread != currentThread
            && AttachThreadInput(currentThread, foregroundThread, true);
        try
        {
            BringWindowToTop(window);
            SetForegroundWindow(window);
        }
        finally
        {
            if (attached) AttachThreadInput(currentThread, foregroundThread, false);
        }

        var deadline = Stopwatch.StartNew();
        while (deadline.ElapsedMilliseconds < 1200)
        {
            if (GetForegroundWindow() == window) return;
            Thread.Sleep(40);
        }
        throw new InvalidOperationException("Windows 未能将目标 Firefox 窗口置于前台。");
    }

    private static IntPtr FindVisibleWindow(int processId)
    {
        var found = IntPtr.Zero;
        EnumWindows((window, _) =>
        {
            if (!IsWindowVisible(window) || GetWindow(window, GwOwner) != IntPtr.Zero) return true;
            GetWindowThreadProcessId(window, out var ownerPid);
            if (ownerPid != (uint)processId) return true;
            found = window;
            return false;
        }, IntPtr.Zero);
        return found;
    }

    private delegate bool EnumWindowsCallback(IntPtr window, IntPtr parameter);

    [DllImport("user32.dll")]
    private static extern bool EnumWindows(EnumWindowsCallback callback, IntPtr parameter);

    [DllImport("user32.dll")]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool IsWindowVisible(IntPtr window);

    [DllImport("user32.dll")] private static extern bool IsIconic(IntPtr window);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] private static extern int GetWindowTextW(IntPtr window, StringBuilder text, int limit);
    [StructLayout(LayoutKind.Sequential)]
    private struct NativeMessage { public IntPtr Window; public uint Id; public UIntPtr WParam; public IntPtr LParam; public uint Time; public int X, Y; public uint Private; }
    [DllImport("user32.dll")] private static extern bool PeekMessageW(out NativeMessage message, IntPtr window, uint min, uint max, uint flags);

    [DllImport("user32.dll")]
    private static extern IntPtr GetWindow(IntPtr window, uint command);

    [DllImport("user32.dll")]
    private static extern uint GetWindowThreadProcessId(IntPtr window, out uint processId);

    [DllImport("user32.dll")]
    private static extern IntPtr GetForegroundWindow();

    [DllImport("user32.dll")]
    private static extern bool ShowWindowAsync(IntPtr window, int command);

    [DllImport("user32.dll")]
    private static extern bool SetForegroundWindow(IntPtr window);

    [DllImport("user32.dll")]
    private static extern bool BringWindowToTop(IntPtr window);

    [DllImport("kernel32.dll")]
    private static extern uint GetCurrentThreadId();

    [DllImport("user32.dll")]
    private static extern bool AttachThreadInput(uint attach, uint attachTo, bool attachState);
}
