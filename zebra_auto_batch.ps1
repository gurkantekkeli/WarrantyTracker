
    param([ValidateRange(0, 1000)][int]$Limit = 0, [switch]$AppHoldsQueryLock, [string]$StopFile)

    $ErrorActionPreference = 'Stop'
    Set-Location -LiteralPath 'C:\WarrantyTracker'
    $python = 'C:\WarrantyTracker\venv\Scripts\python.exe'
    $chrome = 'C:\Program Files (x86)\Google\Chrome\Application\chrome.exe'
    $url = 'https://support.zebra.com/tr/warrantycheck'

    $queue = & $python -c 'import json, sys; from zebra_batch import get_devices; print(json.dumps(dict(devices=get_devices(int(sys.argv[1])))))' $Limit
    if ($LASTEXITCODE -ne 0) { throw 'Zebra kuyrugu okunamadi.' }
    $payload = ConvertFrom-Json -InputObject ($queue -join "`n") -ErrorAction Stop
    $devices = @($payload.devices | Where-Object { $null -ne $_ })
    foreach ($queuedDevice in $devices) {
        if ($queuedDevice.serial_number -isnot [string] -or
            $queuedDevice.serial_number.Trim() -notmatch '^\S+$') {
            throw 'Kuyrukta tekil olmayan veya gecersiz bir seri numarasi var.'
        }
    }
    if ($devices.Count -eq 0) {
        Write-Host 'Bekleyen Zebra cihazi yok.'
        return
    }

    Add-Type -AssemblyName UIAutomationClient
    Add-Type -AssemblyName UIAutomationTypes
    $scope = [System.Windows.Automation.TreeScope]::Descendants
    $any = [System.Windows.Automation.Condition]::TrueCondition
    $valuePattern = [System.Windows.Automation.ValuePattern]::Pattern
    $invokePattern = [System.Windows.Automation.InvokePattern]::Pattern
    $datePattern = '\d{1,2}\s+\p{L}+\.?\s+\d{4}'
    $rowPattern = "^\s*([A-Z0-9][A-Z0-9-]*)\s+($datePattern)\s+($datePattern)\s*$"
    $culture = [System.Globalization.CultureInfo]::InvariantCulture

    Start-Process -FilePath $chrome -ArgumentList @('--incognito', '--new-window', $url)

    $saved = 0
    Write-Output "ZEBRA_QUEUE_TOTAL $($devices.Count)"
    :zebraDevices foreach ($device in $devices) {
        if ($StopFile -and (Test-Path -LiteralPath $StopFile)) {
            Write-Host "Zebra sorgulamasi kullanici tarafindan durduruldu."
            exit 2
        }

        $serial = $device.serial_number.Trim().ToUpperInvariant()
        Write-Host "Demirbas $($device.asset_tag) | Seri $serial"

        $searchWindow = $null
        $deadline = [datetime]::UtcNow.AddSeconds(30)
        while (-not $searchWindow -and [datetime]::UtcNow -lt $deadline) {
            foreach ($process in (Get-Process chrome -ErrorAction SilentlyContinue)) {
                if ($process.MainWindowHandle -eq 0) { continue }

                $window = [System.Windows.Automation.AutomationElement]::FromHandle(
                    $process.MainWindowHandle
                )
                $elements = $window.FindAll($scope, $any)
                $address = $elements | Where-Object {
                    $_.Current.AutomationId -eq 'view_1012'
                } | Select-Object -First 1
                if (-not $address) { continue }

                $addressText = $address.GetCurrentPattern($valuePattern).Current.Value
                if ($addressText -notmatch '^(https://)?support\.zebra\.com/tr/warrantycheck/?([?#].*)?$') {
                    continue
                }

                # Unicode escapes keep these labels intact in Windows PowerShell.
                $fieldLabel = 'Seri numaras' + [char]0x0131
                $field = $elements | Where-Object {
                    $_.Current.Name -eq $fieldLabel -and
                    $_.Current.ControlType.ProgrammaticName -eq 'ControlType.Edit'
                } | Select-Object -First 1
                $button = $elements | Where-Object {
                    $_.Current.Name -eq 'Aramak' -and
                    $_.Current.ControlType.ProgrammaticName -eq 'ControlType.Button' -and
                    $_.Current.IsEnabled
                } | Select-Object -First 1

                if ($field -and $button) {
                    $searchWindow = $window
                    break
                }
            }

            if (-not $searchWindow) { Start-Sleep -Milliseconds 250 }
        }

        if (-not $searchWindow) { throw 'Chrome garanti formu bulunamadi.' }

        $field.SetFocus()
        $field.GetCurrentPattern($valuePattern).SetValue('')
        $field.GetCurrentPattern($valuePattern).SetValue($serial)

        $inputDeadline = [datetime]::UtcNow.AddSeconds(3)
        $actual = $null
        do {
            $currentField = $searchWindow.FindAll($scope, $any) |
                Where-Object {
                    $_.Current.Name -eq $fieldLabel -and
                    $_.Current.ControlType.ProgrammaticName -eq 'ControlType.Edit'
                } | Select-Object -First 1

            if ($currentField) {
                $actual = $currentField.GetCurrentPattern($valuePattern).Current.Value
                if ([string]::Equals($actual, $serial, [StringComparison]::Ordinal)) {
                    break
                }
            }

            Start-Sleep -Milliseconds 100
        } while ([datetime]::UtcNow -lt $inputDeadline)

        if (-not [string]::Equals($actual, $serial, [StringComparison]::Ordinal)) {
            throw "Seri numarasi dogrulanamadi. Beklenen: [$serial], Chrome'dan okunan: [$actual]"
        }
        $button.GetCurrentPattern($invokePattern).Invoke()

        $headingPattern = 'garanti bilgileri\s*:\s*' + [regex]::Escape($serial) + '\s*$'
        $deadline = [datetime]::UtcNow.AddSeconds(30)
        $rows = @()

        do {
            $elements = $searchWindow.FindAll($scope, $any)
            $visibleNames = @($elements | Where-Object {
                -not $_.Current.IsOffscreen
            } | ForEach-Object { $_.Current.Name })

            if ($visibleNames -match 'seri numaras.\s+bulunamad.') {
                Write-Host "ATLANDI | $serial | Zebra: Seri numarasi bulunamadi."
                Start-Sleep -Seconds 2
                continue zebraDevices
            }

            if ($visibleNames -match 'garanti ayr.nt.lar. al.n.rken hata|security verification|security score|access denied|too many requests') {
                $siteError = ($visibleNames | Where-Object {
                    $_ -match 'garanti ayr.nt.lar. al.n.rken hata|security verification|security score|access denied|too many requests'
                } | Select-Object -Unique -First 3) -join ' | '
                $encodedError = [Convert]::ToBase64String(
                    [System.Text.Encoding]::UTF8.GetBytes($siteError)
                )

@'
import base64
import sqlite3
import sys
from contextlib import closing

asset_id, serial, encoded_error = sys.argv[1:]
message = base64.b64decode(encoded_error).decode("utf-8")
db = r"C:\WarrantyTracker\data\warranty.db"

with closing(sqlite3.connect(db, timeout=30)) as connection, connection:
    result = connection.execute("""
        INSERT INTO query_history
            (asset_id, manufacturer, serial_number, query_status, message)
        SELECT asset_id, 'Zebra', TRIM(serial_number), 'ERROR', ?
        FROM assets
        WHERE asset_id = ?
          AND LOWER(TRIM(manufacturer)) = 'zebra'
          AND UPPER(TRIM(serial_number)) = ?
    """, (message, int(asset_id), serial))
    if result.rowcount != 1:
        raise RuntimeError("Hata kaydi icin cihaz eslesmedi.")

print(f"SQLITE SORGU HATASI KAYDEDILDI | {serial} | {message}", flush=True)
'@ | & $python - $device.asset_id $serial $encodedError

                if ($LASTEXITCODE -ne 0) {
                    throw "Zebra hatasi SQLite'a kaydedilemedi: $serial | $siteError"
                }
                throw "Zebra sorgusu durdu: $serial | $siteError"
            }

            if ($visibleNames -match $headingPattern) {
                $tables = $elements | Where-Object {
                    $_.Current.ControlType.ProgrammaticName -in 'ControlType.Table', 'ControlType.DataGrid'
                }
                $rows = @(
                    foreach ($table in $tables) {
                        $names = @($table.FindAll($scope, $any) | ForEach-Object { $_.Current.Name })
                        if ($names -match 'Garanti\s+Biti.') {
                            $names | Where-Object { $_ -match $rowPattern } | Select-Object -Unique
                        }
                    }
                )
            }

            if ($rows.Count -eq 0) { Start-Sleep -Milliseconds 250 }
        } while ($rows.Count -eq 0 -and [datetime]::UtcNow -lt $deadline)

        if ($rows.Count -ne 1) {
            throw "$serial icin tek garanti satiri dogrulanamadi. Bu cihaz kaydedilmedi."
        }

        $row = [regex]::Match($rows[0], $rowPattern, 'IgnoreCase')
        $product = $row.Groups[1].Value
        function Convert-ZebraDate([string]$raw) {
            $text = [regex]::Replace($raw.Trim(), '\s+', ' ').Trim()
            $text = $text -replace '(?<=\p{L})\.(?=\s)', ''
            $formats = [string[]]@('d MMM yyyy', 'dd MMM yyyy', 'd MMMM yyyy', 'dd MMMM yyyy')

            foreach ($cultureName in @('en-US', 'tr-TR')) {
                $dateCulture = [System.Globalization.CultureInfo]::GetCultureInfo($cultureName)
                $parsed = [datetime]::MinValue
                if ([datetime]::TryParseExact(
                    $text, $formats, $dateCulture,
                    [System.Globalization.DateTimeStyles]::None, [ref]$parsed
                )) {
                    return $parsed
                }
            }

            throw "Zebra tarihi okunamadi. Seri: $serial | Ham tarih: [$raw]"
        }

        $start = Convert-ZebraDate $row.Groups[2].Value
        $end = Convert-ZebraDate $row.Groups[3].Value
        $startIso = $start.ToString('yyyy-MM-dd', $culture)
        $endIso = $end.ToString('yyyy-MM-dd', $culture)

@'
import sys
from contextlib import nullcontext
from datetime import date
from query_lock import QueryLock
from zebra_save_result import save_warranty

serial, product, start_text, end_text, app_holds_lock = sys.argv[1:]
start = date.fromisoformat(start_text)
end = date.fromisoformat(end_text)
today = date.today()

if end < start or start > today:
    raise SystemExit("Garanti tarihleri gecersiz.")

with (nullcontext() if app_holds_lock == "True" else QueryLock()):
    save_warranty({
        "manufacturer": "Zebra",
        "serial_number": serial,
        "product_code": product,
        "warranty_start": start_text,
        "warranty_end": end_text,
        "warranty_status": "EXPIRED" if end < today else "ACTIVE",
        "warranty_type": "Manufacturer Warranty",
        "provider": "Zebra Official Website",
        "source_url": "https://support.zebra.com/tr/warrantycheck",
    })
'@ | & $python - $serial $product $startIso $endIso ($AppHoldsQueryLock.IsPresent.ToString())

        if ($LASTEXITCODE -ne 0) { throw "Kayit hatasi: $serial" }
        $saved++
        if ($saved -lt $devices.Count) { Start-Sleep -Seconds 2 }
    }

    Write-Host "Kaydedilen cihaz: $saved"
