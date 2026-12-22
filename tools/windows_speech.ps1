$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$recognizer = $null
try {
    $path = $env:ARANI_SPEECH_AUDIO_PATH
    if (-not $path) { throw 'WAV path was not supplied.' }
    if ((Get-Item -LiteralPath $path).Length -gt [long]$env:ARANI_SPEECH_MAX_AUDIO_BYTES) { throw 'WAV exceeds the configured size limit.' }
    $culture = [System.Globalization.CultureInfo]::GetCultureInfo('en-US')
    $recognizer = New-Object System.Speech.Recognition.SpeechRecognitionEngine -ArgumentList $culture
    $recognizer.LoadGrammar((New-Object System.Speech.Recognition.DictationGrammar))
    $recognizer.SetInputToWaveFile($path)
    $result = $recognizer.Recognize([TimeSpan]::FromSeconds(65))
    if ($result) {
        $text = [string]$result.Text
        $maxChars = [int]$env:ARANI_SPEECH_MAX_CHARS
        if ($text.Length -gt $maxChars) { $text = $text.Substring(0, $maxChars) }
        [Console]::Out.Write($text)
    }
} catch {
    [Console]::Error.WriteLine($_.Exception.Message)
    exit 1
} finally {
    if ($recognizer) { $recognizer.Dispose() }
}
