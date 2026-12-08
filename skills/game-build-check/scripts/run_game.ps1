<#
run_game.ps1 - запуск сборки игры для проверки без окна и звука (навык game-build-check).

  powershell -NoProfile -ExecutionPolicy Bypass -File run_game.ps1 -Exe <Game.exe> -Out <папка> `
      -GameArgs "-bot full -seed 7 -fast" [-Graphics] [-Timeout 90] [-Stall 20]

- Всегда добавляет -batchmode -nosound -nomusic -out <Out> -logFile <Out>\player.log.
- Без -Graphics добавляет -nographics (числа, бот). С -Graphics - рендер есть, окна всё равно нет (запись, замер, smoke).
- Окно процесса скрыто, приоритет BelowNormal, ждёт не дольше -Timeout секунд.
- Если run.jsonl и player.log не растут -Stall секунд - останавливает СВОЙ процесс (по PID) и пишет STALL: разбирать, а не ждать.
- Запись (-record в GameArgs) идёт строго по одной: общий замок Local\GameCheckRecord, следующая ждёт в очереди.
Код выхода: код игры (0 pass, 1 fail, 3 вышло игровое время), 124 - снят по таймауту, 125 - завис (лог не растёт).
#>
param(
    [Parameter(Mandatory = $true)][string]$Exe,
    [Parameter(Mandatory = $true)][string]$Out,
    [string]$GameArgs = "",
    [switch]$Graphics,
    [int]$Timeout = 90,
    [int]$Stall = 20,
    [int]$QueueWaitMin = 60
)
$ErrorActionPreference = "Stop"
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch {}
$Exe = (Resolve-Path $Exe).Path
New-Item -ItemType Directory -Force -Path $Out | Out-Null
$Out = (Resolve-Path $Out).Path
$log = Join-Path $Out "player.log"
$run = Join-Path $Out "run.jsonl"
foreach ($f in @($log, $run)) { if (Test-Path $f) { Remove-Item $f -Force } }

if ($GameArgs -match '(^|\s)-record\s' -and -not $Graphics) { Write-Host "-record требует рендер: добавлен -Graphics"; $Graphics = $true }
if ($GameArgs -match '(^|\s)-perf(\s|$)' -and -not $Graphics) { Write-Host "-perf требует рендер: добавлен -Graphics"; $Graphics = $true }
$flags = @("-batchmode")
if (-not $Graphics) { $flags += "-nographics" }
$flags += @("-nosound", "-nomusic", "-out", "`"$Out`"", "-logFile", "`"$log`"")
$argLine = ($flags -join " ") + " " + $GameArgs

$mutex = $null
if ($GameArgs -match '(^|\s)-record\s') {
    $mutex = New-Object System.Threading.Mutex($false, "Local\GameCheckRecord")
    Write-Host "запись: жду очередь (замок Local\GameCheckRecord)..."
    if (-not $mutex.WaitOne([TimeSpan]::FromMinutes($QueueWaitMin))) { Write-Host "очередь записи занята дольше $QueueWaitMin мин"; exit 126 }
}
try {
    Write-Host "запуск: $Exe $argLine"
    $p = Start-Process -FilePath $Exe -ArgumentList $argLine -WorkingDirectory (Split-Path $Exe) -PassThru -WindowStyle Hidden
    $null = $p.Handle   # без этого PowerShell теряет ExitCode процесса
    try { $p.PriorityClass = 'BelowNormal' } catch {}
    $t0 = Get-Date; $lastGrow = Get-Date; $lastSize = -1; $code = $null
    while ($true) {
        if ($p.WaitForExit(1000)) { $p.WaitForExit(); $code = $p.ExitCode; break }
        $size = 0
        foreach ($f in @($log, $run)) { if (Test-Path $f) { $size += (Get-Item $f).Length } }
        if ($size -ne $lastSize) { $lastSize = $size; $lastGrow = Get-Date }
        $el = ((Get-Date) - $t0).TotalSeconds
        if (((Get-Date) - $lastGrow).TotalSeconds -gt $Stall) {
            Stop-Process -Id $p.Id -Force; $code = 125
            Write-Host "STALL: лог не растёт $Stall с (прошло $([int]$el) с) - смотреть конец $log"; break
        }
        if ($el -gt $Timeout) { Stop-Process -Id $p.Id -Force; $code = 124; Write-Host "TIMEOUT: $Timeout с, процесс $($p.Id) остановлен"; break }
    }
    $secs = [int]((Get-Date) - $t0).TotalSeconds
    Write-Host "EXIT $code за $secs с; журнал $run"
    if (Test-Path $log) {
        $bad = Select-String -Path $log -Pattern 'Exception|Error|error CS' -CaseSensitive | Select-Object -First 5
        if ($bad) { Write-Host "первые строки с ошибками в player.log:"; $bad | ForEach-Object { Write-Host ("  " + $_.Line) } }
    }
    exit $code
}
finally { if ($mutex) { $mutex.ReleaseMutex(); $mutex.Dispose() } }
