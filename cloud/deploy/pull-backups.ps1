# Файл — UTF-8 с BOM, так и оставить: PowerShell 5.1 читает .ps1 без BOM в cp1251,
# и кириллица в кавычках ломает разбор ещё до первой строки.

# Вывоз на ПК трёх вещей для восстановления (DEPLOY.md § 6): копии базы, cloud.env и ключа выдачи.
#   powershell -NoProfile -ExecutionPolicy Bypass -File D:\DentProject\app\cloud\deploy\pull-backups.ps1

param(
    [string]$Destination = "D:\DentProject\backups\cloud",
    [string]$Server      = "root@79.143.180.16",
    [string]$RemoteDir   = "/srv/dentpilot/data/backups",
    [string]$Marker      = "/srv/dentpilot/data/last-pull",
    [string]$ContractsDir = "/srv/dentpilot/data/contracts",
    [string]$CloudDir    = "D:\DentProject\app\cloud",
    [int]$KeepDays       = 30
)

$ErrorActionPreference = "Stop"
$log = Join-Path $Destination "pull.log"
# оборвалась связь посреди вызова — без срока ssh ждёт вечно, и Планировщик снимает задачу молча
$limit = @("-o", "BatchMode=yes", "-o", "ConnectTimeout=15", "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=4")

function Say([string]$text) {
    $line = "{0}  {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $text
    Write-Output $line
    try { Add-Content -Path $log -Value $line -Encoding UTF8 } catch {}
}

# срок обещан соглашением; самая свежая остаётся всегда: встанут копии на сервере — восстанавливать будет не из чего
function Get-OldCopies([string[]]$Names, [datetime]$NowUtc, [int]$Days) {
    $dated = foreach ($n in $Names) {
        if ($n -match '^cloud-(\d{8}-\d{6})(-\d+)?\.db$') {
            [pscustomobject]@{ Name = $n; At = [datetime]::ParseExact($Matches[1], 'yyyyMMdd-HHmmss', [cultureinfo]::InvariantCulture) }
        }
    }
    @($dated | Sort-Object At, Name | Select-Object -SkipLast 1 | Where-Object { $_.At -lt $NowUtc.AddDays(-$Days) } | ForEach-Object { $_.Name })
}

if (-not (Test-Path $Destination)) {
    New-Item -ItemType Directory -Path $Destination | Out-Null
}
Say "pull starting"

# ---- копии базы: что есть на сервере ----
$remote = ssh -n @limit $Server "ls -1 $RemoteDir/cloud-*.db 2>/dev/null"
if ($LASTEXITCODE -ne 0) { Say "ОШИБКА: не удалось получить список копий на $Server"; exit 1 }
$names = @($remote -split "`n" | Where-Object { $_ -match '\S' } | ForEach-Object { Split-Path $_.Trim() -Leaf })
if ($names.Count -eq 0) { Say "ОШИБКА: на сервере нет ни одной копии (app.tools backup ещё не бежал?)"; exit 1 }
Say ("на сервере копий: {0}" -f $names.Count)
# просроченная ещё лежит на сервере: привезли бы её и тут же удалили
$expired = Get-OldCopies $names ([datetime]::UtcNow) $KeepDays
$names = @($names | Where-Object { $expired -notcontains $_ })

$copied = 0
foreach ($name in $names) {
    $local = Join-Path $Destination $name
    if (Test-Path $local) { continue }
    scp @limit -q "${Server}:${RemoteDir}/${name}" $local
    if ($LASTEXITCODE -ne 0) {
        # полукопия хуже отсутствующей: выглядит как бэкап, а восстанавливается в ничто
        if (Test-Path $local) { Remove-Item $local -Force }
        Say "ОШИБКА: копирование $name не удалось"; exit 1
    }
    $copied++
    Say "скопировано $name"
}

# размеры — по словам сервера: обрезанную передачу список файлов не покажет
$remoteSizes = ssh -n @limit $Server "stat -c '%n %s' $RemoteDir/cloud-*.db"
if ($LASTEXITCODE -ne 0) { Say "ОШИБКА: размеры копий на сервере не получены"; exit 1 }
foreach ($line in ($remoteSizes -split "`n" | Where-Object { $_ -match '\S' })) {
    $parts = $line.Trim() -split '\s+'
    $name = Split-Path $parts[0] -Leaf
    $expected = [int64]$parts[1]
    $local = Join-Path $Destination $name
    if (-not (Test-Path $local)) { continue }
    $actual = (Get-Item $local).Length
    if ($actual -ne $expected) {
        Remove-Item $local -Force
        Say "ОШИБКА: $name пришёл как $actual байт, сервер говорит $expected — удалён, повтор завтра"; exit 1
    }
}

# ---- экземпляры документов, подписанные клиниками (contracts.py): файлы лежат рядом с базой, ----
# ---- не в ней — без этой папки копия базы ссылается на файлы, которых нет ----
$contractsLocal = Join-Path $Destination "contracts"
if (-not (Test-Path $contractsLocal)) { New-Item -ItemType Directory -Path $contractsLocal | Out-Null }
ssh -n @limit $Server "test -d $ContractsDir"
# 1 — папки нет; 255 говорит сам ssh, когда связи нет
if ($LASTEXITCODE -gt 1) { Say "ОШИБКА: папку contracts на сервере не проверить"; exit 1 }
if ($LASTEXITCODE -eq 0) {
    # «/.» — содержимое папки в $contractsLocal, а не вложенная contracts\contracts; повтор перезаписывает те же имена
    scp @limit -q -r "${Server}:${ContractsDir}/." $contractsLocal
    if ($LASTEXITCODE -ne 0) { Say "ОШИБКА: папка contracts не скопирована"; exit 1 }
    Say ("экземпляры клиник: {0} файлов локально" -f (Get-ChildItem $contractsLocal -Recurse -File).Count)
} else {
    Say "папки contracts на сервере ещё нет — клиники экземпляров не загружали"
}

# ---- cloud.env и ключ выдачи: две другие вещи для восстановления (DEPLOY.md § 6) ----
$keys = Join-Path $Destination "keys"
if (-not (Test-Path $keys)) { New-Item -ItemType Directory -Path $keys | Out-Null }
scp @limit -q "${Server}:/srv/dentpilot/src/cloud/deploy/cloud.env" (Join-Path $Destination "cloud.env")
if ($LASTEXITCODE -ne 0) { Say "ОШИБКА: cloud.env не скопирован"; exit 1 }
scp @limit -q "${Server}:/srv/dentpilot/keys/2026a.pem" (Join-Path $keys "2026a.pem")
if ($LASTEXITCODE -ne 0) { Say "ОШИБКА: ключ выдачи не скопирован"; exit 1 }

# ---- проверка последней копии: целостность, схема, подписи выдач ключом ----
$newest = Get-ChildItem (Join-Path $Destination "cloud-*.db") | Sort-Object Name | Select-Object -Last 1
$py = Join-Path $CloudDir ".venv\Scripts\python.exe"
if ((Test-Path $py) -and $newest) {
    $env:PYTHONUTF8 = "1"
    $env:DP_LICENSE_KEY = Join-Path $keys "2026a.pem"
    $env:DP_LICENSE_KID = "2026a"
    Push-Location $CloudDir
    try {
        $out = & $py -m app.tools verify-backup $newest.FullName 2>&1 | Out-String
    } finally { Pop-Location }
    if ($LASTEXITCODE -ne 0) { Say ("ОШИБКА: копия {0} не прошла проверку:`n{1}" -f $newest.Name, $out.Trim()); exit 1 }
    Say ("проверена {0}: {1}" -f $newest.Name, (($out -split "`n" | Where-Object { $_ -match 'клиник|подписи' }) -join '; ').Trim())
} else {
    Say "проверка пропущена: нет $py — копия лежит, но не проверена"
}

$local = @(Get-ChildItem (Join-Path $Destination "cloud-*.db") | ForEach-Object { $_.Name })
foreach ($name in (Get-OldCopies $local ([datetime]::UtcNow) $KeepDays)) {
    Remove-Item (Join-Path $Destination $name) -Force
    Say "удалена: старше $KeepDays дней — $name"
}

# ---- отметка на сервере: «копии вывезены тогда-то»; check её читает ----
ssh -n @limit $Server "date -u +%Y-%m-%dT%H:%M:%SZ > $Marker"
if ($LASTEXITCODE -ne 0) { Say "ОШИБКА: отметка на сервере не поставлена"; exit 1 }
Say ("готово: новых {0}, всего локально {1}" -f $copied, (Get-ChildItem (Join-Path $Destination "cloud-*.db")).Count)
