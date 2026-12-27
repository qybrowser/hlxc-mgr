using System.Text;

namespace HumanInputClient.Services;

public enum TypingOpKind
{
    Character,
    Backspace
}

/// <summary>One keystroke action: what to send and how long to wait before sending it.</summary>
public readonly record struct TypingOp(TypingOpKind Kind, string Text, double DelayMs);

public sealed class TypingOptions
{
    /// <summary>Session typing speed in words per minute; one "word" is five characters.</summary>
    public double Wpm { get; set; } = 60;
    public double WpmStd { get; set; } = 10;
    /// <summary>Probability that a character is mistyped (and later corrected).</summary>
    public double ErrorRate { get; set; } = 0.03;
    public double SwapRate { get; set; } = 0.015;
    /// <summary>CJK text goes through pinyin composition, so it is mistyped less often per character.</summary>
    public double CjkErrorRate { get; set; } = 0.012;
    public bool AllowTypos { get; set; } = true;
    /// <summary>Extra multiplier for CJK characters: composition plus candidate selection.</summary>
    public double CjkScale { get; set; } = 2.7;
    /// <summary>Pause inserted at each pseudo-word boundary of CJK text, in seconds (mean, sd).</summary>
    public double CjkWordPauseMean { get; set; } = 0.28;
    public double CjkWordPauseStd { get; set; } = 0.10;
    public string Layout { get; set; } = "qwerty";
    public int? Seed { get; set; }
}

/// <summary>
/// Port of the HumanTyping project (humantyping/typer.py + keyboard.py + language.py) so the
/// desktop client can produce the same keystroke schedule without a Python round trip per key.
/// The model keeps its state machine: per-character time from WPM, word-difficulty and
/// bigram/key-distance boosts, space and punctuation pauses, fatigue drift, neighbour-key typos,
/// anticipation swaps and the backspace reaction time that follows a noticed mistake.
/// CJK text was not covered by the original: it gets pinyin-composition timing and a small
/// confusion table instead of keyboard neighbours.
/// </summary>
public static class HumanTypist
{
    public static List<TypingOp> Plan(string text, TypingOptions? options = null)
        => new MarkovTypist(text, options ?? new TypingOptions()).Run();

    private sealed class MarkovTypist
    {
        // Ported from humantyping/config.py.
        private const double AvgWordLength = 5;
        private const double ProbNoticeError = 0.85;
        private const double DriftCorrectionProb = 0.8;
        private const double ComplexWordErrorMult = 1.5;
        private const double CommonWordErrorMult = 0.5;
        private const double SpeedBoostCommonWord = 0.6;
        private const double SpeedPenaltyComplexWord = 1.3;
        private const double SpeedBoostCloseKeys = 0.5;
        private const double SpeedBoostBigram = 0.4;
        private const double CloseKeyThreshold = 2.0;
        private const double FarKeyThreshold = 4.0;
        private const double FarKeyPenalty = 1.2;
        private const double MinSpeedMultiplier = 0.15;
        private const double KeystrokeStd = 0.03;
        private const double BackspaceMean = 0.12;
        private const double BackspaceStd = 0.02;
        private const double ReactionMean = 0.35;
        private const double ReactionStd = 0.1;
        private const double MinKeystrokeTime = 0.02;
        private const double MinReactionTime = 0.1;
        private const double MinBackspaceTime = 0.03;
        private const double UppercasePenalty = 0.2;
        private const double SpacePauseMean = 0.25;
        private const double SpacePauseStd = 0.05;
        private const double FatigueFactor = 1.0005;
        private const double FatigueCap = 1.5;

        private const string Punctuation = ".,!?;:'\"-()[]{}/";
        private const string Boundaries = " \n\t.,;!?:()[]{}<>\"'";

        private static readonly HashSet<string> CommonWords = new(StringComparer.Ordinal)
        {
            "the", "be", "to", "of", "and", "a", "in", "that", "have", "it", "for", "not", "on",
            "with", "he", "as", "you", "do", "at", "this", "but", "his", "by", "from", "they",
            "we", "say", "her", "she", "or", "an", "will", "my", "one", "all", "would", "there",
            "their", "what", "so", "up", "out", "if", "about", "who", "get", "which", "go", "me",
            "when", "make", "can", "like", "time", "no", "just", "him", "know", "take", "people",
            "into", "year", "your", "good", "some", "could", "them", "see", "other", "than",
            "then", "now", "look", "only", "come", "its", "over", "think", "also", "back",
            "after", "use", "two", "how", "our", "work", "first", "well", "way", "even", "new",
            "want", "because"
        };

        private static readonly HashSet<string> CommonBigrams = new(StringComparer.Ordinal)
        {
            "th", "he", "in", "er", "an", "re", "on", "at", "en", "nd", "ti", "es", "or", "te",
            "of", "ed", "is", "it", "al", "ar", "st", "to", "nt", "ng", "se", "ha", "as", "ou",
            "io", "le", "ve", "co", "me", "de", "hi", "ri", "ro", "ic", "ne", "ea", "ra", "ce"
        };

        /// <summary>Characters a pinyin typist swaps for one another and then corrects.</summary>
        private static readonly Dictionary<char, string> CjkConfusion = new()
        {
            ['的'] = "得地", ['得'] = "的地", ['在'] = "再", ['再'] = "在", ['已'] = "己",
            ['己'] = "已", ['请'] = "清", ['清'] = "请", ['做'] = "作", ['作'] = "做",
            ['到'] = "道", ['道'] = "到", ['是'] = "事", ['事'] = "是", ['有'] = "由",
            ['由'] = "有", ['提'] = "题", ['题'] = "提", ['反'] = "返", ['于'] = "与",
            ['应'] = "因", ['原'] = "愿", ['帐'] = "账", ['账'] = "帐"
        };

        private readonly string _target;
        private readonly TypingOptions _options;
        private readonly Random _rng;
        private readonly KeyboardLayout _keyboard;
        private readonly StringBuilder _current = new();
        private readonly List<TypingOp> _ops = new();
        private readonly double _baseKeystroke;
        private readonly double _sessionWpm;

        private int _mentalCursor;
        private double _fatigue = 1.0;
        private char? _lastChar;
        private bool _lastWasBackspace;
        private int _cjkRun;
        private int _cjkGroup;
        private double _pendingMs;

        public MarkovTypist(string text, TypingOptions options)
        {
            _target = text;
            _options = options;
            _rng = options.Seed is { } seed ? new Random(seed) : Random.Shared;
            _keyboard = new KeyboardLayout(options.Layout);
            _sessionWpm = Math.Max(10, HumanTiming.Normal(_rng, options.Wpm, options.WpmStd));
            _baseKeystroke = 60.0 / (_sessionWpm * AvgWordLength);   // seconds per character
        }

        public List<TypingOp> Run()
        {
            // Startup latency: the hand is on the mouse, not on the keyboard, when typing begins.
            Pause(Math.Clamp(HumanTiming.Normal(_rng, 0.34, 0.13), 0.12, 1.4));

            var budget = Math.Max(32, _target.Length * 10);
            while (budget-- > 0)
            {
                if (_current.Length == _target.Length && _current.ToString() == _target) break;
                if (!Step()) break;
            }
            return _ops;
        }

        private bool Step()
        {
            // Monitoring and correction phase.
            var firstError = _target.Length;
            var shared = Math.Min(_current.Length, _target.Length);
            for (var i = 0; i < shared; i++)
            {
                if (_current[i] != _target[i])
                {
                    firstError = i;
                    break;
                }
            }
            if (_current.Length > _target.Length && firstError == _target.Length) firstError = _target.Length;

            if (firstError < _current.Length && ShouldCorrect(firstError))
            {
                if (!_lastWasBackspace)
                    Pause(Math.Max(MinReactionTime, HumanTiming.Normal(_rng, ReactionMean, ReactionStd)));

                _current.Length -= 1;
                _mentalCursor = _current.Length;
                Emit(TypingOpKind.Backspace, string.Empty,
                    Math.Max(MinBackspaceTime, HumanTiming.Normal(_rng, BackspaceMean, BackspaceStd)));
                _lastWasBackspace = true;
                return true;
            }

            if (_mentalCursor > _current.Length) _mentalCursor = _current.Length;
            if (_mentalCursor >= _target.Length) return false;

            var intended = _target[_mentalCursor];
            _fatigue = Math.Min(FatigueCap, _fatigue * FatigueFactor);

            // Anticipation swap: type the next character first, then the intended one.
            if (_mentalCursor + 1 < _target.Length)
            {
                var after = _target[_mentalCursor + 1];
                if (after != ' ' && after != '\n' && after != intended
                    && HumanTiming.Chance(_rng, _options.SwapRate) && !IsCjk(intended))
                {
                    Emit(TypingOpKind.Character, after.ToString(), KeystrokeTime(after));
                    Emit(TypingOpKind.Character, intended.ToString(), KeystrokeTime(intended));
                    _current.Append(after).Append(intended);
                    _lastChar = intended;
                    _mentalCursor += 2;
                    _lastWasBackspace = false;
                    return true;
                }
            }

            if (Mistypes(intended) && WrongCharacter(intended) is { } wrong)
            {
                Emit(TypingOpKind.Character, wrong.ToString(), KeystrokeTime(wrong));
                _current.Append(wrong);
                _lastChar = wrong;
                _mentalCursor += 1;
                _lastWasBackspace = false;
                return true;
            }

            Emit(TypingOpKind.Character, intended.ToString(), KeystrokeTime(intended));
            _current.Append(intended);
            _lastChar = intended;
            _mentalCursor += 1;
            _lastWasBackspace = false;
            return true;
        }

        private bool ShouldCorrect(int firstError)
        {
            if (_lastWasBackspace) return true;
            if (_mentalCursor >= _target.Length) return true;
            if (_current.Length == 0) return false;

            var lastChar = _current[^1];
            var drift = _current.Length - firstError;

            if (IsBoundary(lastChar)) return true;
            if (drift >= 2) return HumanTiming.Chance(_rng, DriftCorrectionProb);
            return HumanTiming.Chance(_rng, ProbNoticeError);
        }

        private bool Mistypes(char intended)
        {
            if (!_options.AllowTypos || _target.Length < 6) return false;
            var probability = _options.ErrorRate;
            var difficulty = WordDifficulty(CurrentWord());
            if (difficulty == "complex") probability *= ComplexWordErrorMult;
            else if (difficulty == "common") probability *= CommonWordErrorMult;
            if (IsCjk(intended)) probability = Math.Min(probability, _options.CjkErrorRate);
            return HumanTiming.Chance(_rng, probability);
        }

        private char? WrongCharacter(char intended)
        {
            if (IsCjk(intended))
            {
                if (!CjkConfusion.TryGetValue(intended, out var alternatives) || alternatives.Length == 0) return null;
                return alternatives[_rng.Next(alternatives.Length)];
            }
            var neighbor = _keyboard.RandomNeighbor(intended, _rng);
            return neighbor is null || neighbor == intended ? null : neighbor;
        }

        private double KeystrokeTime(char character)
        {
            var time = _baseKeystroke * _fatigue;

            var difficulty = WordDifficulty(CurrentWord());
            if (difficulty == "common") time *= SpeedBoostCommonWord;
            else if (difficulty == "complex") time *= SpeedPenaltyComplexWord;

            if (_lastChar is { } previous)
            {
                if (CommonBigrams.Contains(string.Concat(char.ToLowerInvariant(previous), char.ToLowerInvariant(character))))
                {
                    time *= SpeedBoostBigram;
                }
                else if (_keyboard.TryDistance(previous, character) is { } distance)
                {
                    if (distance > 0 && distance < CloseKeyThreshold) time *= SpeedBoostCloseKeys;
                    else if (distance > FarKeyThreshold) time *= FarKeyPenalty;
                }
            }

            if (character == ' ')
            {
                time += HumanTiming.Normal(_rng, SpacePauseMean, SpacePauseStd);
                _cjkGroup = 0;
            }
            else if (IsCjk(character))
            {
                // Pinyin composition plus picking a candidate, then a pause at each pseudo-word
                // boundary: CJK has no spaces, so without segmentation every interval comes out
                // the same length, which is itself a fingerprint.
                time *= _options.CjkScale;
                if (_cjkGroup <= 0 || _cjkRun >= _cjkGroup)
                {
                    _cjkGroup = _rng.Next(100) < 35 ? 1 : _rng.Next(100) < 70 ? 2 : 3;
                    _cjkRun = 0;
                    time += Math.Max(0, HumanTiming.Normal(_rng, _options.CjkWordPauseMean, _options.CjkWordPauseStd));
                }
                _cjkRun++;
                time += Math.Max(0, HumanTiming.Normal(_rng, 0.02, 0.02));
            }
            else if (char.IsUpper(character))
            {
                time += UppercasePenalty;
            }
            else if (Punctuation.Contains(character) || IsCjkPunctuation(character))
            {
                time += Math.Max(0, HumanTiming.Normal(_rng, 0.11, 0.035));
                _cjkGroup = 0;   // a punctuation mark also ends the current pseudo-word
            }

            time = Math.Max(MinSpeedMultiplier * _baseKeystroke, time);
            var sampled = HumanTiming.Normal(_rng, time, KeystrokeStd);
            return Math.Max(MinKeystrokeTime, sampled);
        }

        private string? CurrentWord()
        {
            var index = _mentalCursor;
            if (index >= _target.Length) return null;
            var start = index;
            while (start > 0 && _target[start - 1] != ' ' && !IsCjkBoundary(_target[start - 1])) start--;
            var end = index;
            while (end < _target.Length && _target[end] != ' ' && !IsCjkBoundary(_target[end])) end++;
            return _target[start..end];
        }

        private static bool IsBoundary(char c)
            => Boundaries.Contains(c) || IsCjkPunctuation(c);

        private static bool IsCjkBoundary(char c) => IsCjkPunctuation(c);

        private static string WordDifficulty(string? word)
        {
            if (string.IsNullOrEmpty(word)) return "normal";
            var trimmed = word.Trim(Punctuation.ToCharArray());
            if (trimmed.Length == 0) return "normal";
            if (CommonWords.Contains(trimmed.ToLowerInvariant())) return "common";
            // CJK runs have no spaces, so they would always look "long". Their per-character cost
            // is already modelled by CjkScale and the pseudo-word pause, so keep them normal.
            if (trimmed.Any(IsCjk))
                return trimmed.All(c => c is '的' or '了' or '是' or '在' or '我' or '有' or '和' or '不')
                    ? "common" : "normal";
            if (trimmed.Length > 8) return "complex";
            if (trimmed.Any(c => c is 'z' or 'x' or 'q' or 'j')) return "complex";
            return "normal";
        }

        private void Pause(double seconds) => _pendingMs += Math.Max(0, seconds) * 1000.0;

        private void Emit(TypingOpKind kind, string text, double advanceSeconds = 0)
        {
            var delay = _pendingMs + Math.Max(0, advanceSeconds) * 1000.0;
            _pendingMs = 0;
            _ops.Add(new TypingOp(kind, text, delay));
        }

        public static bool IsCjk(char c)
            => c is >= '\u3400' and <= '\u4DBF' or >= '\u4E00' and <= '\u9FFF'
                or >= '\uF900' and <= '\uFAFF' or >= '\u3040' and <= '\u30FF';

        private static bool IsCjkPunctuation(char c)
            => c is '，' or '。' or '！' or '？' or '；' or '：' or '、' or '（' or '）' or '《' or '》'
                or '“' or '”' or '…' or '—' or '～' or '·';
    }

    /// <summary>QWERTY/AZERTY grid from humantyping/keyboard.py, used for key distance and typos.</summary>
    private sealed class KeyboardLayout
    {
        private readonly string[] _grid;
        private readonly Dictionary<char, (int Row, int Column)> _positions = new();

        public KeyboardLayout(string layout)
        {
            _grid = layout.ToLowerInvariant() switch
            {
                "azerty" =>
                [
                    "&é\"'(-è_çà)=", "azertyuiop^$", "qsdfghjklmù*", "wxcvbn,;:!"
                ],
                _ =>
                [
                    "`1234567890-=", "qwertyuiop[]\\", "asdfghjkl;'", "zxcvbnm,./"
                ]
            };
            for (var row = 0; row < _grid.Length; row++)
            for (var column = 0; column < _grid[row].Length; column++)
                _positions.TryAdd(_grid[row][column], (row, column));

            if (layout.Equals("azerty", StringComparison.OrdinalIgnoreCase))
                for (var i = 0; i < 10; i++)
                    _positions.TryAdd((char)('1' + i), _positions.TryGetValue(_grid[0][i], out var p) ? p : (0, i));
        }

        public double Distance(char a, char b)
            => TryDistance(a, b) ?? 99;

        /// <summary>Null when either character has no key on this layout (CJK, emoji, symbols).</summary>
        public double? TryDistance(char a, char b)
        {
            if (!_positions.TryGetValue(Normalize(a), out var first)) return null;
            if (!_positions.TryGetValue(Normalize(b), out var second)) return null;
            var dr = first.Row - second.Row;
            var dc = first.Column - second.Column;
            return Math.Sqrt(dr * dr + dc * dc);
        }

        public char? RandomNeighbor(char character, Random rng)
        {
            var key = Normalize(character);
            if (!_positions.TryGetValue(key, out var position)) return null;

            var neighbors = new List<char>(8);
            for (var dr = -1; dr <= 1; dr++)
            for (var dc = -1; dc <= 1; dc++)
            {
                if (dr == 0 && dc == 0) continue;
                var row = position.Row + dr;
                var column = position.Column + dc;
                if (row < 0 || row >= _grid.Length) continue;
                if (column < 0 || column >= _grid[row].Length) continue;
                neighbors.Add(_grid[row][column]);
            }
            if (neighbors.Count == 0) return null;
            var pick = neighbors[rng.Next(neighbors.Count)];
            return char.IsUpper(character) ? char.ToUpperInvariant(pick) : pick;
        }

        private static char Normalize(char c)
        {
            var lowered = char.ToLowerInvariant(c);
            var decomposed = lowered.ToString().Normalize(System.Text.NormalizationForm.FormD);
            return decomposed.Length > 0 ? decomposed[0] : lowered;
        }
    }
}
