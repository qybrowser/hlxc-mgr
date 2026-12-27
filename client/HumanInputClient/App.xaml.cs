using System.Diagnostics;
using System.IO;
using System.Windows;
using System.Windows.Threading;
using HumanInputClient.Services;
namespace HumanInputClient;
public partial class App : Application
{
    private LocalApiServer? _managed;
    private DispatcherTimer? _parentTimer;
    protected override async void OnStartup(StartupEventArgs e)
    {
        if (!e.Args.Contains("--managed")) { base.OnStartup(e); new MainWindow().Show(); return; }
        ShutdownMode=ShutdownMode.OnExplicitShutdown;
        string Arg(string key) { var n=Array.IndexOf(e.Args,key);if(n<0||n+1>=e.Args.Length)throw new ArgumentException(key);return e.Args[n+1]; }
        try
        {
            int parentId=int.Parse(Arg("--parent-pid"));using var parent=Process.GetProcessById(parentId);var started=parent.StartTime;
            var token=File.ReadAllText(Arg("--token-file")).Trim();if(token.Length<32)throw new ArgumentException("A managed access token is required.");
            _managed=new LocalApiServer(InputServiceFactory.Create(),token){InstanceId=Arg("--instance-id")};
            await _managed.StartAsync(int.Parse(Arg("--port")));
            _parentTimer=new DispatcherTimer{Interval=TimeSpan.FromSeconds(2)};
            _parentTimer.Tick+=(_,_)=>{try{using var p=Process.GetProcessById(parentId);if(p.HasExited||p.StartTime!=started)Shutdown();}catch{Shutdown();}};
            _parentTimer.Start();
        }
        catch (Exception exc) { try { var dir=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData),"HLXC");Directory.CreateDirectory(dir);File.AppendAllText(Path.Combine(dir,"humaninput.log"),DateTime.UtcNow.ToString("o")+" managed startup failed: "+exc+Environment.NewLine); } catch {} Shutdown(1); }
    }
    protected override void OnExit(ExitEventArgs e)
    {
        _parentTimer?.Stop();if(_managed is not null)_managed.StopAsync().GetAwaiter().GetResult();
        MimeEngine.Shutdown();
        base.OnExit(e);
    }
}
