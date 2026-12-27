using System.Diagnostics;
using System.IO;
using System.Net.Sockets;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text.Json;
using System.Windows;
using System.Windows.Interop;
using System.Windows.Media;
using System.Windows.Media.Imaging;

namespace HumanInputClient.Services;

public sealed partial class LocalApiServer
{
    public string InstanceId { get; set; } = "";
    private readonly SemaphoreSlim _desktopGate = new(1, 1);
    private CancellationTokenSource? _activeInputCancel;
    private readonly Dictionary<string, ManagedFrame> _frames = new();
    private record ManagedFrame(int Pid, IntPtr Window, int Left, int Top, int Width, int Height, DateTime Created, ManagedFrame? Parent = null);
    private record CropArgs(double ViewportWidth, double ViewportHeight, double X, double Y, double Width, double Height);
    private record SnapshotArgs(int ProcessId, CropArgs? Crop);
    private record FrameArgs(string FrameId, double X = 0, double Y = 0, string Text = "");
    private async Task<bool> HandleManagedAsync(NetworkStream stream, HttpRequest request, CancellationToken cancellation)
    {
        if (InstanceId.Length == 0 || !request.Path.StartsWith("/managed/")) return false;
        if (request.Method != "POST") throw new ApiRequestException("Managed operations require POST.");
        if (request.Path == "/managed/cancel-input")
        {
            CancelInput(request);
            await WriteJsonAsync(stream, 200, new { ok = true }, cancellation);
            return true;
        }
        await _desktopGate.WaitAsync(cancellation);
        try
        {
            object result;
            if (request.Path == "/managed/shutdown")
            {
                await WriteJsonAsync(stream, 200, new { ok = true }, cancellation);
                _ = Application.Current.Dispatcher.BeginInvoke(() => Application.Current.Shutdown());
                return true;
            }
            if (request.Path.StartsWith("/managed/browser/", StringComparison.Ordinal))
            {
                result = await ExecuteBrowserInputAsync(request, cancellation);
            }
            else if (request.Path == "/managed/snapshot")
            {
                var args = JsonSerializer.Deserialize<SnapshotArgs>(request.Body, JsonOptions)!;
                try { _ = CurrentFrame(args.ProcessId); }
                catch { WindowActivationService.ActivateProcessWindow(args.ProcessId); }
                await Task.Delay(200, cancellation);
                var frame = CurrentFrame(args.ProcessId);
                if (frame.Width < 100 || frame.Height < 100 || frame.Width > 16000 || frame.Height > 10000)
                    throw new ApiRequestException("Invalid browser window size.");
                var original = frame;
                if (args.Crop is { } crop)
                {
                    double scale = frame.Width / crop.ViewportWidth;
                    double inset = frame.Height - crop.ViewportHeight * scale;
                    if (!double.IsFinite(scale) || !double.IsFinite(inset) || crop.ViewportWidth < 200 || crop.ViewportHeight < 100 || scale < .25 || scale > 8 || inset < -3 || inset > 300*scale || crop.X<0 || crop.Y<0 || crop.Width<100 || crop.Height<100 || crop.X+crop.Width>crop.ViewportWidth+1 || crop.Y+crop.Height>crop.ViewportHeight+1)
                        throw new ApiRequestException("Cannot safely map captcha bounds into the browser window.");
                    int left=(int)Math.Round(crop.X*scale), top=(int)Math.Round(Math.Max(0,inset)+crop.Y*scale);
                    int width=(int)Math.Round(crop.Width*scale), height=(int)Math.Round(crop.Height*scale);
                    if(left<0||top<0||width<1||height<1||left+width>frame.Width+2||top+height>frame.Height+2)throw new ApiRequestException("Captcha rectangle is outside the browser.");
                    frame=frame with {Left=frame.Left+left,Top=frame.Top+top,Width=Math.Min(width,frame.Width-left),Height=Math.Min(height,frame.Height-top),Parent=original};
                }
                var bitmap = Capture(frame);
                if (original != CurrentFrame(args.ProcessId) with { Created = original.Created })
                    throw new ApiRequestException("Browser moved during screenshot.");
                var id = Guid.NewGuid().ToString("N");
                foreach (var old in _frames.Where(x => (DateTime.UtcNow-x.Value.Created).TotalSeconds>120).Select(x=>x.Key).ToArray()) _frames.Remove(old);
                if (_frames.Count >= 8) _frames.Clear();
                _frames[id] = frame;
                using var bytes = new MemoryStream();
                var encoder = new JpegBitmapEncoder { QualityLevel = 85 };
                encoder.Frames.Add(BitmapFrame.Create(bitmap));encoder.Save(bytes);
                result = new { ok = true, frame_id = id, width = bitmap.PixelWidth, height = bitmap.PixelHeight,
                    image = "data:image/jpeg;base64," + Convert.ToBase64String(bytes.ToArray()) };
            }
            else if (request.Path is "/managed/check" or "/managed/click" or "/managed/type")
            {
                var args = JsonSerializer.Deserialize<FrameArgs>(request.Body, JsonOptions)!;
                if (!_frames.TryGetValue(args.FrameId, out var frame) || (DateTime.UtcNow-frame.Created).TotalSeconds>120)
                    throw new ApiRequestException("Screenshot expired.");
                bool Valid() { try { var parent=frame.Parent??frame; return parent == CurrentFrame(frame.Pid) with { Created = parent.Created }; } catch { return false; } }
                if (!Valid()) throw new ApiRequestException("Target browser is no longer foreground or its bounds changed.");
                using var inputCancel = CancellationTokenSource.CreateLinkedTokenSource(cancellation);
                Interlocked.Exchange(ref _activeInputCancel, inputCancel);
                try
                {
                if (request.Path == "/managed/click")
                {
                    if (!double.IsFinite(args.X) || !double.IsFinite(args.Y) || args.X<=0 || args.X>=1 || args.Y<=0 || args.Y>=1)
                        throw new ApiRequestException("Point must be inside screenshot.");
                    await _input.ClickMouseAsync(frame.Left+(int)(args.X*frame.Width),frame.Top+(int)(args.Y*frame.Height),1,1,MouseButtonKind.Left,inputCancel.Token,Valid);
                }
                if (request.Path == "/managed/type")
                {
                    if (string.IsNullOrWhiteSpace(args.Text) || args.Text.Length > 1000 || args.Text.Any(c => c=='\r' || c=='\n' || char.IsControl(c)))
                        throw new ApiRequestException("Text must be a single line with 1-1000 characters.");
                    await _input.TypeTextAsync(args.Text, false, inputCancel.Token, Valid);
                }
                result = new { ok = true };
                }
                finally { Interlocked.Exchange(ref _activeInputCancel, null); }
            }
            else throw new ApiRequestException("Unknown managed operation.");
            await WriteJsonAsync(stream, 200, result, cancellation);
            return true;
        }
        finally { _desktopGate.Release(); }
    }
    private static ManagedFrame CurrentFrame(int pid)
    {
        var window = GetForegroundWindow();GetWindowThreadProcessId(window,out var actual);
        if (window==IntPtr.Zero || actual!=pid || !GetClientRect(window,out var rect)) throw new ApiRequestException("Browser is not foreground.");
        var point=new NativePoint();if(!ClientToScreen(window,ref point))throw new ApiRequestException("Cannot measure browser.");
        return new(pid,window,point.X,point.Y,rect.Right,rect.Bottom,DateTime.UtcNow);
    }
    private static BitmapSource Capture(ManagedFrame f, bool resize = true)
    {
        var screen=GetDC(IntPtr.Zero);var memory=CreateCompatibleDC(screen);var bitmap=CreateCompatibleBitmap(screen,f.Width,f.Height);var old=SelectObject(memory,bitmap);
        try
        {
            if (!BitBlt(memory,0,0,f.Width,f.Height,screen,f.Left,f.Top,0x00CC0020|0x40000000))throw new IOException("Window screenshot failed.");
            var source=Imaging.CreateBitmapSourceFromHBitmap(bitmap,IntPtr.Zero,Int32Rect.Empty,BitmapSizeOptions.FromEmptyOptions());
            double scale=resize ? Math.Min(1,Math.Min(1600d/f.Width,1200d/f.Height)) : 1;
            BitmapSource result=scale<1?new TransformedBitmap(source,new ScaleTransform(scale,scale)):source;
            result.Freeze();return result;
        }
        finally { SelectObject(memory,old);DeleteObject(bitmap);DeleteDC(memory);ReleaseDC(IntPtr.Zero,screen); }
    }
    [StructLayout(LayoutKind.Sequential)] private struct NativeRect { public int Left,Top,Right,Bottom; }
    [StructLayout(LayoutKind.Sequential)] private struct NativePoint { public int X,Y; }
    [DllImport("user32.dll")] private static extern IntPtr SetThreadDpiAwarenessContext(IntPtr value);
    [DllImport("user32.dll")] private static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] private static extern uint GetWindowThreadProcessId(IntPtr hwnd,out uint pid);
    [DllImport("user32.dll")] private static extern bool GetClientRect(IntPtr hwnd,out NativeRect rect);
    [DllImport("user32.dll")] private static extern bool ClientToScreen(IntPtr hwnd,ref NativePoint point);
    [DllImport("user32.dll")] private static extern IntPtr GetDC(IntPtr hwnd);
    [DllImport("user32.dll")] private static extern int ReleaseDC(IntPtr hwnd,IntPtr dc);
    [DllImport("gdi32.dll")] private static extern IntPtr CreateCompatibleDC(IntPtr dc);
    [DllImport("gdi32.dll")] private static extern IntPtr CreateCompatibleBitmap(IntPtr dc,int width,int height);
    [DllImport("gdi32.dll")] private static extern IntPtr SelectObject(IntPtr dc,IntPtr obj);
    [DllImport("gdi32.dll")] private static extern bool DeleteObject(IntPtr obj);
    [DllImport("gdi32.dll")] private static extern bool DeleteDC(IntPtr dc);
    [DllImport("gdi32.dll")] private static extern bool BitBlt(IntPtr dest,int x,int y,int width,int height,IntPtr source,int sx,int sy,int operation);
}
