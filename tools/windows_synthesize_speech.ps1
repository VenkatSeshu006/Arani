$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech

$synthesizer = $null
try {
    $text = $env:ARANI_SYNTH_TEXT
    $path = $env:ARANI_SYNTH_AUDIO_PATH
    if (-not $text -or -not $path) { throw 'Speech text or output path was not supplied.' }
    if ($text.Length -gt 2000) { throw 'Speech text exceeds the configured character limit.' }

    $synthesizer = New-Object System.Speech.Synthesis.SpeechSynthesizer
    $synthesizer.SetOutputToWaveFile($path)
    $synthesizer.Speak($text)
} catch {
    [Console]::Error.WriteLine($_.Exception.Message)
    exit 1
} finally {
    if ($synthesizer) { $synthesizer.Dispose() }
}
