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
    [int]$KeepLocal      = 60
)

$ErrorActionPreference = "Stop"
$log = Join-Path $Destination "pull.log"

function Say([string]$text) {
    $line = "{0}  {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $text
    Write-Output $line
    try { Add-Content -Path $log -Value $line -Encoding UTF8 } catch {}
}

if (-not (Test-Path $Destination)) {
    New-Item -ItemType Directory -Path $Destination | Out-Null
}
Say "pull starting"

# ---- копии базы: что есть на сервере ----
$remote = ssh -o BatchMode=yes -o ConnectTimeout=15 $Server "ls -1 $RemoteDir/cloud-*.db 2>/dev/null"
if ($LASTEXITCODE -ne 0) { Say "ОШИБКА: не удалось получить список копий на $Server"; exit 1 }
$names = @($remote -split "`n" | Where-Object { $_ -match '\S' } | ForEach-Object { Split-Path $_.Trim() -Leaf })
if ($names.Count -eq 0) { Say "ОШИБКА: на сервере нет ни одной копии (app.tools backup ещё не бежал?)"; exit 1 }
Say ("на сервере копий: {0}" -f $names.Count)

$copied = 0
foreach ($name in $names) {
    $local = Join-Path $Destination $name
    if (Test-Path $local) { continue }
    scp -o BatchMode=yes -q "${Server}:${RemoteDir}/${name}" $local
    if ($LASTEXITCODE -ne 0) {
        # полукопия хуже отсутствующей: выглядит как бэкап, а восстанавливается в ничто
        if (Test-Path $local) { Remove-Item $local -Force }
        Say "ОШИБКА: копирование $name не удалось"; exit 1
    }
    $copied++
    Say "скопировано $name"
}

# размеры — по словам сервера: обрезанную передачу список файлов не покажет
$remoteSizes = ssh -o BatchMode=yes $Server "stat -c '%n %s' $RemoteDir/cloud-*.db"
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
ssh -o BatchMode=yes $Server "test -d $ContractsDir"
if ($LASTEXITCODE -eq 0) {
    # «/.» — содержимое папки в $contractsLocal, а не вложенная contracts\contracts; повтор перезаписывает те же имена
    scp -o BatchMode=yes -q -r "${Server}:${ContractsDir}/." $contractsLocal
    if ($LASTEXITCODE -ne 0) { Say "ОШИБКА: папка contracts не скопирована"; exit 1 }
    Say ("экземпляры клиник: {0} файлов локально" -f (Get-ChildItem $contractsLocal -Recurse -File).Count)
} else {
    Say "папки contracts на сервере ещё нет — клиники экземпляров не загружали"
}

# ---- cloud.env и ключ выдачи: две другие вещи для восстановления (DEPLOY.md § 6) ----
$keys = Join-Path $Destination "keys"
if (-not (Test-Path $keys)) { New-Item -ItemType Directory -Path $keys | Out-Null }
scp -o BatchMode=yes -q "${Server}:/srv/dentpilot/src/cloud/deploy/cloud.env" (Join-Path $Destination "cloud.env")
if ($LASTEXITCODE -ne 0) { Say "ОШИБКА: cloud.env не скопирован"; exit 1 }
scp -o BatchMode=yes -q "${Server}:/srv/dentpilot/keys/2026a.pem" (Join-Path $keys "2026a.pem")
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

# ---- старые локальные: сервер держит 30, ПК — больше ----
$all = Get-ChildItem (Join-Path $Destination "cloud-*.db") | Sort-Object Name
if ($all.Count -gt $KeepLocal) {
    $all | Select-Object -First ($all.Count - $KeepLocal) | ForEach-Object { Remove-Item $_.FullName -Force; Say ("удалена старая {0}" -f $_.Name) }
}

# ---- отметка на сервере: «копии вывезены тогда-то»; check её читает ----
ssh -o BatchMode=yes $Server "date -u +%Y-%m-%dT%H:%M:%SZ > $Marker"
if ($LASTEXITCODE -ne 0) { Say "ОШИБКА: отметка на сервере не поставлена"; exit 1 }
Say ("готово: новых {0}, всего локально {1}" -f $copied, (Get-ChildItem (Join-Path $Destination "cloud-*.db")).Count)
