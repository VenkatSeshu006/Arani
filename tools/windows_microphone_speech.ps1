$ErrorActionPreference = 'Stop'

$recognizer = $null
try {
    Add-Type -AssemblyName System.Speech
    $seconds = [Math]::Min([Math]::Max([int]$env:ARANI_MIC_MAX_SECONDS, 1), 20)
    $maxChars = [Math]::Min([Math]::Max([int]$env:ARANI_MIC_MAX_CHARS, 1), 10000)
    $culture = [System.Globalization.CultureInfo]::GetCultureInfo('en-US')
    $recognizer = New-Object System.Speech.Recognition.SpeechRecognitionEngine -ArgumentList $culture
    $recognizer.LoadGrammar((New-Object System.Speech.Recognition.DictationGrammar))
    $recognizer.SetInputToDefaultAudioDevice()
    $result = $recognizer.Recognize([TimeSpan]::FromSeconds($seconds))
    if ($null -ne $result -and -not [string]::IsNullOrWhiteSpace($result.Text)) {
        $text = [string]$result.Text
        if ($text.Length -gt $maxChars) { $text = $text.Substring(0, $maxChars) }
        [Console]::Out.Write($text)
    }
} catch {
    [Console]::Error.Write($_.Exception.Message)
    exit 1
} finally {
    if ($null -ne $recognizer) { $recognizer.Dispose() }
}
