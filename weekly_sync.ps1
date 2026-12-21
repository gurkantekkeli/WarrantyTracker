$Root = "C:\WarrantyTracker"
$Python = "$Root\venv\Scripts\python.exe"

$ErrorActionPreference = "Stop"

Set-Location $Root

$env:PYTHONIOENCODING = "utf-8"
$env:PYTHONUNBUFFERED = "1"
$env:PLAYWRIGHT_BROWSERS_PATH = "$Root\browsers"

Write-Host "HAFTALIK GARANTI KONTROLU BASLATILDI"

& $Python "$Root\weekly_assets.py" --weekly

$Result = $LASTEXITCODE

if ($Result -ne 0) {

    Write-Host "HAFTALIK GOREV BASARISIZ" -ForegroundColor Red

    exit $Result

}

Write-Host "HAFTALIK GOREV SONLANDI"

exit 0

