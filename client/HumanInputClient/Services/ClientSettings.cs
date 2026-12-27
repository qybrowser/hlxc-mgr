using System.IO;
using System.Text.Json;

namespace HumanInputClient.Services;

public sealed class ClientSettings
{
    private static readonly string SettingsPath = Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData),
        "HumanInputClient", "settings.json");

    public int Port { get; set; } = 9009;
    public string Token { get; set; } = "";

    /// <summary>Local MIME-mouse trajectory service. Empty disables it and uses the built-in generator.</summary>
    public string MimeUrl { get; set; } = "http://127.0.0.1:9021";

    /// <summary>Port for the bundled mime_engine.exe (and for a manual sidecar on the same port).</summary>
    public int MimePort { get; set; } = 9021;

    /// <summary>Start mime\mime_engine.exe automatically when it ships next to the client.</summary>
    public bool UseBundledMime { get; set; } = true;

    /// <summary>Typing speed handed to the HumanTyping model.</summary>
    public double TypingWpm { get; set; } = 60;

    /// <summary>Whether the typing model may mistype a character and correct it with backspace.</summary>
    public bool AllowTypos { get; set; } = true;

    public static ClientSettings Load()
    {
        try
        {
            if (File.Exists(SettingsPath))
                return JsonSerializer.Deserialize<ClientSettings>(File.ReadAllText(SettingsPath)) ?? new();
        }
        catch (IOException) { }
        catch (JsonException) { }
        return new ClientSettings();
    }

    public void Save()
    {
        var directory = Path.GetDirectoryName(SettingsPath)!;
        Directory.CreateDirectory(directory);
        File.WriteAllText(SettingsPath, JsonSerializer.Serialize(this));
    }
}
