using System.Windows;
using System.Windows.Controls;
using System.ComponentModel;
using HumanInputClient.Services;

namespace HumanInputClient;

public partial class MainWindow : Window
{
    private readonly InputAutomationService _input;
    private readonly LocalApiServer _api;
    private readonly ClientSettings _settings;
    private bool _allowClose;

    public MainWindow()
    {
        InitializeComponent();
        _settings = ClientSettings.Load();
        _settings.Port = _settings.Port is >= 1024 and <= 65535 ? _settings.Port : 9009;
        _settings.Token = (_settings.Token ?? "").Trim();
        _input = InputServiceFactory.Create(_settings);
        ApiPortBox.Text = _settings.Port.ToString();
        _api = new LocalApiServer(_input, _settings.Token);
        ApiTokenBox.Text = _settings.Token;
        CopyTokenButton.IsEnabled = !string.IsNullOrEmpty(_settings.Token);
        ApiTokenBox.TextChanged += ApiTokenBox_TextChanged;
        ApiPortBox.TextChanged += ApiPortBox_TextChanged;
        Loaded += Window_Loaded;
        TypingWpmBox.Text = _input.Typing.Wpm.ToString("0");
        TypoCheckBox.IsChecked = _input.Typing.AllowTypos;
        MimeUrlBox.Text = _settings.MimeUrl;
        UpdateTimingOptions();
        TypingWpmBox.LostFocus += (_, _) => UpdateTimingOptions();
        TypoCheckBox.Click += (_, _) => UpdateTimingOptions();
        MimeUrlBox.LostFocus += (_, _) => ApplyTrajectorySource();
    }

    private async void Window_Loaded(object sender, RoutedEventArgs e)
        => await StartApiAsync();

    private async void StartApiButton_Click(object sender, RoutedEventArgs e)
        => await StartApiAsync();

    private async Task StartApiAsync()
    {
        try
        {
            var port = ReadInt(ApiPortBox, 9009);
            _api.Token = ApiTokenBox.Text.Trim();
            _settings.Port = port;
            _settings.Token = _api.Token;
            SaveSettings();
            await _api.StartAsync(port);
            ApiStateText.Text = $"运行中：http://127.0.0.1:{port}";
            ApiStateText.Foreground = (System.Windows.Media.Brush)FindResource("AccentBrush");
            ApiPortBox.IsEnabled = false;
            StartApiButton.IsEnabled = false;
            StopApiButton.IsEnabled = true;
            SetStatus("本地 API 已启动");
        }
        catch (Exception ex)
        {
            ApiStateText.Text = ex.Message;
            ApiStateText.Foreground = (System.Windows.Media.Brush)FindResource("ErrorBrush");
            SetStatus("API 启动失败", isError: true);
        }
    }

    private async void StopApiButton_Click(object sender, RoutedEventArgs e)
    {
        await StopApiAsync();
        SetStatus("本地 API 已停止");
    }

    private void CopyTokenButton_Click(object sender, RoutedEventArgs e)
    {
        if (string.IsNullOrEmpty(_api.Token))
        {
            SetStatus("访问令牌为空，当前 API 不校验令牌");
            return;
        }
        try
        {
            Clipboard.SetText(_api.Token);
            SetStatus("访问令牌已复制");
        }
        catch (Exception ex) { SetStatus(ex.Message, isError: true); }
    }

    private void ApiTokenBox_TextChanged(object sender, TextChangedEventArgs e)
    {
        _api.Token = ApiTokenBox.Text.Trim();
        _settings.Token = _api.Token;
        CopyTokenButton.IsEnabled = !string.IsNullOrEmpty(_api.Token);
        SaveSettings();
    }

    private void ApiPortBox_TextChanged(object sender, TextChangedEventArgs e)
    {
        var port = ReadInt(ApiPortBox);
        if (port is >= 1024 and <= 65535)
        {
            _settings.Port = port;
            SaveSettings();
        }
    }

    private void SaveSettings()
    {
        try { _settings.Save(); }
        catch (Exception ex) { SetStatus($"设置保存失败：{ex.Message}", isError: true); }
    }

    private async void Window_Closing(object? sender, CancelEventArgs e)
    {
        if (_allowClose) return;
        e.Cancel = true;
        await StopApiAsync();
        _allowClose = true;
        Close();
    }    private async Task StopApiAsync()
    {
        await _api.StopAsync();
        ApiStateText.Text = "服务未启动";
        ApiStateText.Foreground = (System.Windows.Media.Brush)FindResource("MutedBrush");
        ApiPortBox.IsEnabled = true;
        StartApiButton.IsEnabled = true;
        StopApiButton.IsEnabled = false;
    }

    private async void ClickButton_Click(object sender, RoutedEventArgs e)
    {
        try
        {
            var buttonTag = (ClickButtonBox.SelectedItem as ComboBoxItem)?.Tag?.ToString();
            var button = Enum.TryParse<MouseButtonKind>(buttonTag, out var parsed)
                ? parsed
                : MouseButtonKind.Left;
            await _input.ClickMouseAsync(
                ReadInt(ClickXBox), ReadInt(ClickYBox),
                ReadInt(ClickWidthBox, 1), ReadInt(ClickHeightBox, 1), button);
            SetStatus("点击完成");
        }
        catch (Exception ex) { SetStatus(ex.Message, isError: true); }
    }

    private async void MoveButton_Click(object sender, RoutedEventArgs e)
    {
        try
        {
            await _input.MoveMouseAsync(ReadInt(MoveXBox), ReadInt(MoveYBox));
            SetStatus("鼠标移动完成");
        }
        catch (Exception ex) { SetStatus(ex.Message, isError: true); }
    }

    private async void ScrollButton_Click(object sender, RoutedEventArgs e)
    {
        try
        {
            await _input.ScrollMouseAsync(ReadInt(ScrollXBox), ReadInt(ScrollYBox), ReadInt(ScrollNotchesBox));
            SetStatus("滚轮操作完成");
        }
        catch (Exception ex) { SetStatus(ex.Message, isError: true); }
    }

    private async void TypeButton_Click(object sender, RoutedEventArgs e)
    {
        var text = TextToTypeBox.Text;
        var useClipboard = ClipboardCheckBox.IsChecked == true;
        var restoreWindow = WindowState != WindowState.Minimized;
        try
        {
            UpdateTimingOptions();
            WindowState = WindowState.Minimized;
            await Task.Delay(700);
            await _input.TypeTextAsync(text, useClipboard);
            if (restoreWindow)
            {
                WindowState = WindowState.Normal;
                Activate();
            }
            SetStatus("文本输入完成（未发送）");
        }
        catch (Exception ex)
        {
            if (restoreWindow) WindowState = WindowState.Normal;
            SetStatus(ex.Message, isError: true);
        }
    }

    private void UpdateTimingOptions()
    {
        var wpm = ReadInt(TypingWpmBox, 60);
        _input.Typing.Wpm = Math.Clamp(wpm, 15, 200);
        _input.Typing.AllowTypos = TypoCheckBox.IsChecked == true;
        _settings.TypingWpm = _input.Typing.Wpm;
        _settings.AllowTypos = _input.Typing.AllowTypos;
        SaveSettings();
    }

    private void ApplyTrajectorySource()
    {
        var url = (MimeUrlBox.Text ?? "").Trim();
        _settings.MimeUrl = url;
        SaveSettings();
        try
        {
            _input.TrajectorySource?.Dispose();
            if (string.IsNullOrEmpty(url) || url is "off" or "none" or "0")
            {
                _input.TrajectorySource = null;
                SetStatus("鼠标轨迹改用内置生成器");
                return;
            }
            _input.TrajectorySource = new MimeTrajectoryClient(url);
            _input.UseModelTrajectory = true;
            _input.TrajectorySource.Warmup();
            SetStatus($"鼠标轨迹服务：{url}");
        }
        catch (Exception ex) { SetStatus(ex.Message, isError: true); }
    }

    private static int ReadInt(TextBox box, int fallback = 0)
        => int.TryParse(box.Text, out var value) ? value : fallback;

    private void SetStatus(string message, bool isError = false)
    {
        StatusText.Text = message;
        StatusText.Foreground = (System.Windows.Media.Brush)FindResource(isError ? "ErrorBrush" : "MutedBrush");
    }
}
