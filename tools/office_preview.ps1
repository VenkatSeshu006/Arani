# For trusted, locally generated OOXML only. Never open arbitrary downloads.
param([Parameter(Mandatory)][string]$Source,[Parameter(Mandatory)][string]$Destination)
$ErrorActionPreference = 'Stop'
$file = Get-Item -LiteralPath $Source
if ($file.Extension -notin '.docx','.pptx') { throw 'Expected a Word or PowerPoint file' }
if (Test-Path -LiteralPath $Destination) { throw 'Choose an unused preview path' }
$app = $null
$document = $null
try {
    if ($file.Extension -eq '.docx') {
        $app = New-Object -ComObject Word.Application
        $app.Visible = $false
        $app.DisplayAlerts = 0
        $app.AutomationSecurity = 3
        $document = $app.Documents.Open($file.FullName, $false, $true, $false)
        $document.ExportAsFixedFormat($Destination, 17)
    } else {
        $app = New-Object -ComObject PowerPoint.Application
        $document = $app.Presentations.Open($file.FullName, -1, 0, 0)
        $document.SaveAs($Destination, 32)
    }
} finally {
    if ($document) {
        if ($file.Extension -eq '.docx') { $document.Close(0) } else { $document.Close() }
    }
    if ($app) {
        if ($file.Extension -eq '.docx') { $app.Quit() }
        # PowerPoint can share an existing process with the interactive user.
        [void][Runtime.InteropServices.Marshal]::ReleaseComObject($app)
    }
}
