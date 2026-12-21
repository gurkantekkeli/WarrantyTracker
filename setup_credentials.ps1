$ErrorActionPreference = "Stop"

$Data = Join-Path $PSScriptRoot "data"

New-Item -ItemType Directory -Path $Data -Force |
    Out-Null

$ReaderFile = Join-Path $Data "mysql_password.enc"
$WriterFile = Join-Path $Data "mysql_writer_password.enc"

if (
    (Test-Path $ReaderFile) -or
    (Test-Path $WriterFile)
) {
    throw "Credential files already exist."
}

$ReaderPassword = Read-Host "MySQL reader password" -AsSecureString
$WriterPassword = Read-Host "MySQL writer password" -AsSecureString

if (
    $ReaderPassword.Length -eq 0 -or
    $WriterPassword.Length -eq 0
) {
    throw "Passwords cannot be empty."
}

$ReaderPassword |
    ConvertFrom-SecureString |
    Set-Content $ReaderFile -Encoding ASCII

$WriterPassword |
    ConvertFrom-SecureString |
    Set-Content $WriterFile -Encoding ASCII

Write-Host "Encrypted credentials saved."
