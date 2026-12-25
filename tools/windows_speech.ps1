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
    [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
    $remaining = [int]$env:ARANI_SPEECH_MAX_CHARS
    $captions = $env:ARANI_SPEECH_CAPTIONS -eq '1'
    while ($remaining -gt 0) {
        $result = $recognizer.Recognize([TimeSpan]::FromSeconds(65))
        if (-not $result) { break }
        $text = [string]$result.Text
        if ($text.Length -gt $remaining) { $text = $text.Substring(0, $remaining) }
        $remaining -= $text.Length + 2
        if ($captions) {
            $audio = $result.Audio
            if (-not $audio) { throw 'No timing information for this phrase.' }
            $cue = @{
                start = [long]$audio.AudioPosition.TotalMilliseconds
                end = [long]($audio.AudioPosition + $audio.Duration).TotalMilliseconds
                text = $text
            }
            [Console]::Out.WriteLine(($cue | ConvertTo-Json -Compress))
        } else {
            [Console]::Out.WriteLine($text)
        }
    }
} catch {
    [Console]::Error.WriteLine($_.Exception.Message)
    exit 1
} finally {
    if ($recognizer) { $recognizer.Dispose() }
}
