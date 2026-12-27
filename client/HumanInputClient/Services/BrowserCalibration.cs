using System.Runtime.InteropServices;
using System.Windows.Media;
using System.Windows.Media.Imaging;

namespace HumanInputClient.Services;

public sealed partial class LocalApiServer
{
    private record Marker(NativePoint First, NativePoint Second, uint FirstColor, uint SecondColor);
    private record Calibration(ManagedFrame Frame, Marker Left, Marker Right, double Ax, double Ay,
        double ScaleX, double ScaleY, long Expires)
    {
        public int X(double css) => (int)Math.Round(Left.First.X + (css - Ax) * ScaleX);
        public int Y(double css) => (int)Math.Round(Left.First.Y + (css - Ay) * ScaleY);
    }

    private readonly Dictionary<string, Calibration> _browserCalibrations = new();

    private object CalibrateBrowser(BrowserInputArgs args, ManagedFrame frame)
    {
        var dx = args.AnchorBX - args.AnchorAX;
        var dy = args.AnchorBY - args.AnchorAY;
        if (!double.IsFinite(dx) || !double.IsFinite(dy) || dx < 170 || dy < 120
            || frame.Width < 200 || frame.Height < 160 || frame.Width > 8000 || frame.Height > 5000)
            throw new ApiRequestException("The Firefox calibration markers have invalid dimensions.");

        var source = new FormatConvertedBitmap(Capture(frame, resize: false), PixelFormats.Bgra32, null, 0);
        int stride = source.PixelWidth * 4;
        var bytes = new byte[stride * source.PixelHeight];
        source.CopyPixels(bytes, stride, 0);
        var first = FindMarker(frame, bytes, stride, args.Token[..6], args.Token[6..12], first: true);
        var second = FindMarker(frame, bytes, stride, args.Token[12..18], args.Token[18..24], first: false);
        if (first is null || second is null)
            throw new ApiRequestException("The prepared Firefox viewport is not visible on the desktop.");
        var scaleX = (second.First.X - first.First.X) / dx;
        var scaleY = (second.First.Y - first.First.Y) / dy;
        if (scaleX < .45 || scaleX > 6 || scaleY < .45 || scaleY > 6 || Math.Abs(scaleX - scaleY) > .05)
            throw new ApiRequestException("Firefox viewport calibration failed its scale check.");

        var now = Environment.TickCount64;
        foreach (var old in _browserCalibrations.Where(item => item.Value.Expires <= now).Select(item => item.Key).ToArray())
            _browserCalibrations.Remove(old);
        var calibrated = new Calibration(frame, first, second, args.AnchorAX, args.AnchorAY, scaleX, scaleY, now + 60_000);
        if (!CalibrationVisible(calibrated)) throw new ApiRequestException("The foreground Firefox tab changed.");
        _browserCalibrations[args.Token] = calibrated;
        return new { ok = true };
    }

    private static Marker? FindMarker(ManagedFrame frame, byte[] bytes, int stride, string a, string b, bool first)
    {
        uint colorA = ColorRef(a), colorB = ColorRef(b);
        uint Read(int x, int y)
        {
            int i = y * stride + x * 4;
            return (uint)(bytes[i] << 16 | bytes[i + 1] << 8 | bytes[i + 2]);
        }
        int leftLimit = first ? 0 : frame.Width / 2;
        int rightLimit = first ? frame.Width / 2 : frame.Width;
        int topLimit = first ? 0 : frame.Height / 2;
        int bottomLimit = first ? frame.Height * 3 / 4 : frame.Height;
        for (int y = topLimit; y < bottomLimit; y += 2)
        for (int x = leftLimit; x < rightLimit; x += 2)
        {
            if (!CloseColor(Read(x, y), colorA)) continue;
            int left = x, right = x;
            while (left > 0 && x - left < 50 && CloseColor(Read(left - 1, y), colorA)) left--;
            while (right + 1 < frame.Width && right - x < 50 && CloseColor(Read(right + 1, y), colorA)) right++;
            int width = right - left + 1;
            if (width < 4 || width > 50) continue;
            int cx = (left + right) / 2, nextX = cx + width;
            if (nextX >= frame.Width || !CloseColor(Read(nextX, y), colorB)) continue;
            int top = y, bottom = y;
            while (top > 0 && y - top < 50 && CloseColor(Read(cx, top - 1), colorA)) top--;
            while (bottom + 1 < frame.Height && bottom - y < 50 && CloseColor(Read(cx, bottom + 1), colorA)) bottom++;
            int height = bottom - top + 1, cy = (top + bottom) / 2;
            if (height < 4 || Math.Abs(height - width) > 3 || !CloseColor(Read(nextX, cy), colorB)) continue;
            return new Marker(new NativePoint { X = frame.Left + cx, Y = frame.Top + cy },
                new NativePoint { X = frame.Left + nextX, Y = frame.Top + cy }, colorA, colorB);
        }
        return null;
    }

    private static uint ColorRef(string rgb)
    {
        uint color = Convert.ToUInt32(rgb, 16);
        return (color >> 16) | (color & 0x00ff00) | ((color & 0x0000ff) << 16);
    }

    private static bool CloseColor(uint pixel, uint expected) => pixel <= 0xffffff
        && Math.Abs((int)(pixel & 255) - (int)(expected & 255)) <= 4
        && Math.Abs((int)((pixel >> 8) & 255) - (int)((expected >> 8) & 255)) <= 4
        && Math.Abs((int)(pixel >> 16) - (int)(expected >> 16)) <= 4;

    private static bool CalibrationVisible(Calibration calibration)
    {
        var frame = calibration.Frame;
        if (calibration.Expires <= Environment.TickCount64
            || frame != CurrentFrame(frame.Pid) with { Created = frame.Created }) return false;
        var screen = GetDC(IntPtr.Zero);
        if (screen == IntPtr.Zero) return false;
        try
        {
            bool Visible(Marker marker) => CloseColor(GetPixel(screen, marker.First.X, marker.First.Y), marker.FirstColor)
                && CloseColor(GetPixel(screen, marker.Second.X, marker.Second.Y), marker.SecondColor);
            return Visible(calibration.Left) && Visible(calibration.Right);
        }
        finally { ReleaseDC(IntPtr.Zero, screen); }
    }

    [DllImport("gdi32.dll")] private static extern uint GetPixel(IntPtr dc, int x, int y);
}
