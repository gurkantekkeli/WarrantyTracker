param(
    [switch]$Apply
)

$ErrorActionPreference = "Stop"

$Root = "C:\WarrantyTracker"
$Python = "$Root\venv\Scripts\python.exe"
$PasswordFile = "$Root\data\mysql_writer_password.enc"

if (-not (Test-Path $PasswordFile)) {
    throw "Writer parola dosyasi bulunamadi."
}

$SecurePassword = (Get-Content $PasswordFile -Raw).Trim() |
    ConvertTo-SecureString

$BSTR = [Runtime.InteropServices.Marshal]::SecureStringToBSTR(
    $SecurePassword
)

try {

    $env:WARRANTY_MYSQL_WRITER_PASSWORD = `
        [Runtime.InteropServices.Marshal]::PtrToStringBSTR($BSTR)

    $env:PYTHONIOENCODING = "utf-8"
    $env:PYTHONUNBUFFERED = "1"

    if ($Apply) {

        & $Python "$Root\sync_warranty_to_mysql.py" --apply

    }
    else {

        & $Python "$Root\sync_warranty_to_mysql.py"

    }

    if ($LASTEXITCODE -ne 0) {
        throw "MYSQL GARANTI AKTARIMI BASARISIZ."
    }

}
finally {

    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($BSTR)

    Remove-Item Env:\WARRANTY_MYSQL_WRITER_PASSWORD `
        -ErrorAction SilentlyContinue

}

