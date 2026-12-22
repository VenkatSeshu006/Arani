$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$storageFileType = [Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime]
$bitmapDecoderType = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
$softwareBitmapType = [Windows.Graphics.Imaging.SoftwareBitmap, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
$ocrEngineType = [Windows.Media.Ocr.OcrEngine, Windows.Media.Ocr, ContentType=WindowsRuntime]
$languageType = [Windows.Globalization.Language, Windows.Globalization, ContentType=WindowsRuntime]

function Wait-WinRtOperation($operation, [Type] $resultType) {
    $method = [System.WindowsRuntimeSystemExtensions].GetMethods() |
        Where-Object {
            $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and
            $_.GetParameters().Count -eq 1 -and
            $_.GetParameters()[0].ParameterType.IsGenericType -and
            $_.GetParameters()[0].ParameterType.GetGenericTypeDefinition().FullName -eq 'Windows.Foundation.IAsyncOperation`1'
        } | Select-Object -First 1
    if (-not $method) { throw 'Windows Runtime async bridge is unavailable.' }
    $task = $method.MakeGenericMethod($resultType).Invoke($null, @($operation))
    return $task.GetAwaiter().GetResult()
}

$stream = $null
$bitmap = $null
try {
    $path = $env:ARANI_OCR_IMAGE_PATH
    if (-not $path) { throw 'Image path was not supplied.' }
    if ((Get-Item -LiteralPath $path).Length -gt [long]$env:ARANI_OCR_MAX_IMAGE_BYTES) { throw 'Image exceeds the configured size limit.' }
    $file = Wait-WinRtOperation ($storageFileType::GetFileFromPathAsync($path)) $storageFileType
    $stream = Wait-WinRtOperation ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream, Windows.Storage.Streams, ContentType=WindowsRuntime])
    $decoder = Wait-WinRtOperation ($bitmapDecoderType::CreateAsync($stream)) $bitmapDecoderType
    if ([long]$decoder.PixelWidth * [long]$decoder.PixelHeight -gt [long]$env:ARANI_OCR_MAX_IMAGE_PIXELS) { throw 'Image exceeds the configured pixel limit.' }
    $bitmap = Wait-WinRtOperation ($decoder.GetSoftwareBitmapAsync()) $softwareBitmapType
    $languages = $ocrEngineType::AvailableRecognizerLanguages
    $language = $languages | Where-Object { $_.LanguageTag -eq 'en-US' } | Select-Object -First 1
    if (-not $language) { $language = $languages | Where-Object { $_.LanguageTag -eq 'en-GB' } | Select-Object -First 1 }
    $engine = if ($language) { $ocrEngineType::TryCreateFromLanguage($language) } else { $ocrEngineType::TryCreateFromUserProfileLanguages() }
    if (-not $engine) { throw 'Windows could not initialize its local OCR engine.' }
    $recognized = Wait-WinRtOperation ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult, Windows.Media.Ocr, ContentType=WindowsRuntime])
    $text = [string]$recognized.Text
    $maxChars = [int]$env:ARANI_OCR_MAX_CHARS
    if ($text.Length -gt $maxChars) { $text = $text.Substring(0, $maxChars) }
    [Console]::Out.Write($text)
} catch {
    [Console]::Error.WriteLine($_.Exception.Message)
    exit 1
} finally {
    if ($bitmap) { $bitmap.Dispose() }
    if ($stream) { $stream.Dispose() }
}
