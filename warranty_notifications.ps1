param([switch]$Manual)

$ErrorActionPreference = "Stop"

$PHP = "C:\xampp\php\php.exe"
$SnipeIT = "C:\xampp\htdocs\snipe-it"
$Log = "C:\WarrantyTracker\logs\warranty_notifications.log"

[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)

Set-Location $SnipeIT

Add-Content $Log "============================================================" -Encoding UTF8

Add-Content $Log "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') - BILDIRIM KONTROLU" -Encoding UTF8

$MailArguments = @("--send")

    if ($Manual) {

        $MailArguments += "--manual"

    }

    & $PHP artisan snipeit:warranty-notify @MailArguments 2>&1 |
    ForEach-Object {
        Add-Content $Log ([string]$_) -Encoding UTF8

        if ($Manual) {
            Write-Output ([string]$_)
        }
    }

$Result = $LASTEXITCODE

Add-Content $Log "SONUC KODU: $Result" -Encoding UTF8

exit $Result

