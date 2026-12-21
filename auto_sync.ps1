$ErrorActionPreference = "Stop"

$Root = "C:\WarrantyTracker"
$Python = "$Root\venv\Scripts\python.exe"
$LogFile = "$Root\logs\sync.log"

$env:PLAYWRIGHT_BROWSERS_PATH = "$Root\browsers"
$env:PYTHONIOENCODING = "utf-8"

[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

Set-Location $Root

function Write-Log {
    param([string]$Message)

    Add-Content -Path $LogFile -Value $Message -Encoding UTF8
}

try {

    $SecurePassword = Get-Content "$Root\data\mysql_password.enc" |
        ConvertTo-SecureString

    $BSTR = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($SecurePassword)

    try {
        $env:WT_MYSQL_PASSWORD = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($BSTR)
    }
    finally {
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($BSTR)
    }

    Write-Log "============================================================"
    Write-Log "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') - SYNC START"

    $Result = & $Python -c "import os; from sync_assets import synchronize; synchronize(os.environ.pop('WT_MYSQL_PASSWORD'))"

    $ExitCode = $LASTEXITCODE

    $Result | ForEach-Object {
        Write-Log $_
    }

    if ($ExitCode -ne 0) {
        throw "Python senkronizasyon hatasi: $ExitCode"
    }

    Write-Log "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') - SYNC SUCCESS"

}
catch {

    Write-Log "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') - ERROR: $_"
    exit 1

}
finally {

    Remove-Item Env:WT_MYSQL_PASSWORD -ErrorAction SilentlyContinue

}
