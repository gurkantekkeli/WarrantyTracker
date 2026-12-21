param([switch]$Manual)

$ErrorActionPreference = "Stop"

$Root = "C:\WarrantyTracker"
$Python = "$Root\venv\Scripts\python.exe"
$PHP = "C:\xampp\php\php.exe"
$SnipeIT = "C:\xampp\htdocs\snipe-it"
$Log = "$Root\logs\monthly_report.log"

$env:PYTHONIOENCODING = "utf-8"
$env:PYTHONUNBUFFERED = "1"

[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)

function Write-Log {
    param([string]$Message)

    Add-Content $Log `
        "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') | $Message" `
        -Encoding UTF8
}

$Mutex = New-Object System.Threading.Mutex(
    $false,
    "Global\WarrantyTrackerQueryLock"
)

$Acquired = $false

try {

    try {

        $Acquired = $Mutex.WaitOne(
            [TimeSpan]::FromMinutes(30)
        )

    }
    catch [System.Threading.AbandonedMutexException] {

        $Acquired = $true

    }

    if (-not $Acquired) {

        throw "Ortak islem kilidi 30 dakika icinde alinamadi."

    }

    Write-Log "ORTAK ISLEM KILIDI ALINDI"

    Write-Log "========================================"
    Write-Log "AYLIK GARANTI RAPORU BASLADI"

    Set-Location $Root

    Write-Log "ENVANTER SENKRONIZASYONU BASLADI"

    & powershell.exe -NoProfile -NonInteractive `
        -ExecutionPolicy Bypass `
        -File "$Root\auto_sync.ps1"

    if ($LASTEXITCODE -ne 0) {
        throw "Envanter senkronizasyonu basarisiz."
    }

    Write-Log "ENVANTER SENKRONIZASYONU TAMAMLANDI"

    & $Python "$Root\monthly_report.py" 2>&1 |
        ForEach-Object {
            Write-Log ([string]$_)
        }

    if ($LASTEXITCODE -ne 0) {
        throw "Excel raporu olusturulamadi."
    }

    Write-Log "EXCEL RAPORU HAZIR"

    Set-Location $SnipeIT

    $MailArguments = @("--send")

    if ($Manual) {

        $MailArguments += "--manual"

    }

    & $PHP artisan snipeit:warranty-monthly @MailArguments 2>&1 |
        ForEach-Object {
            Write-Log ([string]$_)

            if ($Manual) {
                Write-Output ([string]$_)
            }
        }

    if ($LASTEXITCODE -ne 0) {
        throw "Aylik rapor gonderimi basarisiz."
    }

    Write-Log "AYLIK RAPOR ISLEMI TAMAMLANDI"
    Write-Log "========================================"

    exit 0

}
catch {

    Write-Log "HATA: $_"

    if ($Manual) {
        Write-Output "HATA: $_"
    }

    exit 1

}

finally {

    if ($Acquired) {

        $Mutex.ReleaseMutex()

        Write-Log "ORTAK ISLEM KILIDI KALDIRILDI"

    }

    $Mutex.Dispose()

}
