namespace HumanInputClient.Services;

/// <summary>
/// Builds the input service the same way for the interactive window and for managed mode, so the
/// managed API and the manual path always share one trajectory source and one typing model.
///
/// Trajectory source precedence:
///   1. HUMANINPUT_MIME_URL — "off"/"none"/"0" disables, anything else is used verbatim.
///   2. mime\mime_engine.exe next to the client — started in the background, then used.
///   3. ClientSettings.MimeUrl — e.g. a mime_sidecar.py you started yourself.
///   4. nothing — built-in generator only.
/// </summary>
public static class InputServiceFactory
{
    public static InputAutomationService Create(ClientSettings? settings = null)
    {
        settings ??= ClientSettings.Load();

        var service = new InputAutomationService();
        service.Typing.Wpm = settings.TypingWpm is >= 15 and <= 200 ? settings.TypingWpm : 60;
        service.Typing.AllowTypos = settings.AllowTypos;

        var port = settings.MimePort is >= 1024 and <= 65535 ? settings.MimePort : 9021;
        var fromEnvironment = (Environment.GetEnvironmentVariable("HUMANINPUT_MIME_URL") ?? "").Trim();
        var configured = fromEnvironment.Length > 0 ? fromEnvironment : (settings.MimeUrl ?? "").Trim();
        // "auto"/"bundled" 表示交给自带引擎；"off"/"none"/"0" 表示不启用。
        if (configured is "auto" or "bundled") configured = "";

        if (IsOff(configured))
        {
            service.UseModelTrajectory = false;
            return service;
        }

        var bundled = MimeEngineHost.Locate();
        var useBundled = settings.UseBundledMime && bundled is not null;

        if (useBundled && (configured.Length == 0 || IsLoopbackDefault(configured, port)))
        {
            StartBundledEngine(service, port);
            return service;
        }

        if (configured.Length > 0)
        {
            Attach(service, configured);
            return service;
        }

        if (useBundled) StartBundledEngine(service, port);
        return service;
    }

    private static bool IsOff(string value)
        => value is "off" or "none" or "0";

    /// <summary>默认地址 http://127.0.0.1:9021 与自带引擎是同一个端口，没必要两套。</summary>
    private static bool IsLoopbackDefault(string url, int port)
        => url.Replace(" ", "") is var u
           && (u == $"http://127.0.0.1:{port}" || u == $"http://localhost:{port}");

    private static void Attach(InputAutomationService service, string url)
    {
        service.TrajectorySource = new MimeTrajectoryClient(url);
        service.UseModelTrajectory = true;
        service.TrajectorySource.Warmup();
    }

    /// <summary>
    /// Starts (or attaches to) the bundled engine off the UI thread: model load takes 1–3 s and the
    /// client must not block on it. Moves that happen before it is ready simply use the built-in
    /// generator, so nothing has to retry.
    /// </summary>
    private static void StartBundledEngine(InputAutomationService service, int port)
    {
        service.UseModelTrajectory = true;
        _ = Task.Run(async () =>
        {
            var url = await MimeEngine.EnsureStartedAsync(port).ConfigureAwait(false);
            if (url is null) return;
            var client = new MimeTrajectoryClient(url);
            client.Warmup();
            service.TrajectorySource = client;
        });
    }
}
