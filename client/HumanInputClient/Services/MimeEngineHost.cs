using System.Diagnostics;
using System.IO;
using System.Net.Http;
using System.Runtime.InteropServices;

namespace HumanInputClient.Services;

/// <summary>
/// mime_engine.exe 的生命周期管理：随客户端启动、随客户端退出（用 Job Object 保证崩溃时
/// 也一起结束）。引擎把 MIME-mouse 的模型与代码打成一个 onedir 包，模型常驻内存，因此
/// 一次点击的轨迹请求只需 0.5–2 s，而不是每次重启进程的 5–8 s。
/// </summary>
public sealed class MimeEngineHost : IDisposable
{
    private const int JobObjectInfoClassExtendedLimit = 9;
    private const uint JobObjectLimitKillOnJobClose = 0x2000;

    private readonly string _executable;
    private readonly int _port;
    private Process? _process;
    private IntPtr _job;
    private bool _external;

    public MimeEngineHost(string executable, int port)
    {
        _executable = executable;
        _port = port is >= 1024 and <= 65535 ? port : 9021;
    }

    public string Url => $"http://127.0.0.1:{_port}";

    /// <summary>True while the engine we started is alive (or a service already answered on the port).</summary>
    public bool IsRunning => _external || _process is { HasExited: false };

    /// <summary>客户端目录下的 mime\mime_engine.exe，没有就是没打包。</summary>
    public static string? Locate()
    {
        var explicitPath = Environment.GetEnvironmentVariable("HUMANINPUT_MIME_ENGINE");
        if (!string.IsNullOrWhiteSpace(explicitPath) && File.Exists(explicitPath)) return explicitPath;

        // 产物放在 HumanInputClient\mime\ 下；运行时二进制在 bin\...\net8.0-windows，
        // 所以既查 exe 同级（发布布局），也向上找若干层（开发布局）。
        var directory = new DirectoryInfo(AppContext.BaseDirectory);
        for (var depth = 0; depth < 6 && directory is not null; depth++)
        {
            var candidate = Path.Combine(directory.FullName, "mime", "mime_engine.exe");
            if (File.Exists(candidate)) return candidate;
            var flat = Path.Combine(directory.FullName, "mime_engine.exe");
            if (File.Exists(flat)) return flat;
            directory = directory.Parent;
        }
        return null;
    }

    /// <summary>端口上是否已有可用服务（开发时手动起的 mime_sidecar.py 也算）。</summary>
    public async Task<bool> ProbeAsync(int timeoutMs = 700)
    {
        try
        {
            using var client = new HttpClient { Timeout = TimeSpan.FromMilliseconds(timeoutMs) };
            var body = await client.GetStringAsync($"{Url}/health").ConfigureAwait(false);
            return body.Contains("mime-mouse", StringComparison.OrdinalIgnoreCase);
        }
        catch (Exception)
        {
            return false;
        }
    }

    public async Task<bool> EnsureRunningAsync(CancellationToken cancellationToken = default)
    {
        if (await ProbeAsync().ConfigureAwait(false))
        {
            _external = true;
            return true;
        }

        if (_process is { HasExited: false }) return true;
        if (!File.Exists(_executable)) return false;

        var start = new ProcessStartInfo(_executable)
        {
            Arguments = $"--serve --port {_port}",
            WorkingDirectory = Path.GetDirectoryName(_executable)!,
            UseShellExecute = false,
            CreateNoWindow = true
        };
        try
        {
            _process = Process.Start(start);
        }
        catch (Exception)
        {
            return false;
        }
        if (_process is null) return false;

        AssignToKillOnCloseJob(_process);

        var deadline = DateTime.UtcNow.AddSeconds(45);
        while (DateTime.UtcNow < deadline)
        {
            cancellationToken.ThrowIfCancellationRequested();
            if (_process.HasExited) return false;
            if (await ProbeAsync(500).ConfigureAwait(false)) return true;
            await Task.Delay(250, cancellationToken).ConfigureAwait(false);
        }
        return false;
    }

    private void AssignToKillOnCloseJob(Process process)
    {
        try
        {
            _job = CreateJobObject(IntPtr.Zero, null);
            if (_job == IntPtr.Zero) return;
            var info = new JobObjectExtendedLimitInformation
            {
                BasicLimitInformation = new JobObjectBasicLimitInformation { LimitFlags = JobObjectLimitKillOnJobClose }
            };
            var size = Marshal.SizeOf<JobObjectExtendedLimitInformation>();
            var buffer = Marshal.AllocHGlobal(size);
            try
            {
                Marshal.StructureToPtr(info, buffer, false);
                if (!SetInformationJobObject(_job, JobObjectInfoClassExtendedLimit, buffer, (uint)size))
                {
                    CloseHandle(_job);
                    _job = IntPtr.Zero;
                    return;
                }
            }
            finally
            {
                Marshal.FreeHGlobal(buffer);
            }
            if (!AssignProcessToJobObject(_job, process.Handle))
            {
                CloseHandle(_job);
                _job = IntPtr.Zero;
            }
        }
        catch (Exception)
        {
            // 绑不上 Job 只意味着没有崩溃兜底，正常 Dispose 仍然会结束它。
        }
    }

    public void Dispose()
    {
        var process = _process;
        _process = null;
        if (process is not null)
        {
            try
            {
                if (!process.HasExited)
                {
                    process.Kill(entireProcessTree: true);
                    process.WaitForExit(3000);
                }
            }
            catch (Exception) { }
            finally { process.Dispose(); }
        }
        if (_job != IntPtr.Zero)
        {
            CloseHandle(_job);
            _job = IntPtr.Zero;
        }
        _external = false;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct JobObjectBasicLimitInformation
    {
        public long PerProcessUserTimeLimit;
        public long PerJobUserTimeLimit;
        public uint LimitFlags;
        public UIntPtr MinimumWorkingSetSize;
        public UIntPtr MaximumWorkingSetSize;
        public uint ActiveProcessLimit;
        public UIntPtr Affinity;
        public uint PriorityClass;
        public uint SchedulingClass;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct IoCounters
    {
        public ulong ReadOperationCount;
        public ulong WriteOperationCount;
        public ulong OtherOperationCount;
        public ulong ReadTransferCount;
        public ulong WriteTransferCount;
        public ulong OtherTransferCount;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct JobObjectExtendedLimitInformation
    {
        public JobObjectBasicLimitInformation BasicLimitInformation;
        public IoCounters IoInfo;
        public UIntPtr ProcessMemoryLimit;
        public UIntPtr JobMemoryLimit;
        public UIntPtr PeakProcessMemoryUsed;
        public UIntPtr PeakJobMemoryUsed;
    }

    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern IntPtr CreateJobObject(IntPtr securityAttributes, string? name);

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool SetInformationJobObject(IntPtr job, int infoClass, IntPtr info, uint length);

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool AssignProcessToJobObject(IntPtr job, IntPtr process);

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool CloseHandle(IntPtr handle);
}

/// <summary>进程内唯一的引擎实例：交互窗口和 --managed 模式共用。</summary>
public static class MimeEngine
{
    private static readonly object Gate = new();
    private static MimeEngineHost? _host;

    public static string? Url { get; private set; }

    public static string? LastError { get; private set; }

    /// <summary>按需启动自带引擎；返回可用的服务地址，失败返回 null。</summary>
    public static async Task<string?> EnsureStartedAsync(int port, CancellationToken cancellationToken = default)
    {
        lock (Gate)
        {
            if (Url is not null) return Url;
        }

        var executable = MimeEngineHost.Locate();
        if (executable is null)
        {
            LastError = "客户端目录没有 mime\\mime_engine.exe";
            return null;
        }

        var host = new MimeEngineHost(executable, port);
        var ok = await host.EnsureRunningAsync(cancellationToken).ConfigureAwait(false);
        lock (Gate)
        {
            if (!ok)
            {
                LastError = "mime_engine.exe 启动失败";
                host.Dispose();
                return null;
            }
            _host = host;
            Url = host.Url;
            LastError = null;
            return Url;
        }
    }

    public static void Shutdown()
    {
        lock (Gate)
        {
            _host?.Dispose();
            _host = null;
            Url = null;
        }
    }
}
