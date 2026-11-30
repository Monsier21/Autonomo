# switch  : disable v2 tasks (not deleted), create "GameLauncher v3 AGENT" (at logon), start the agent now.
# restore : stop the v3 agent, disable its task, enable v2 tasks back.
$dir = Split-Path -Parent $MyInvocation.MyCommand.Path
$v2tasks = @('GameLauncher v2 FULL', 'GameLauncher v2 TICK')
$name = 'GameLauncher v3 AGENT'
$pyw = "$dir\.venv\Scripts\pythonw.exe"

function Stop-Agent {
    Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' OR Name='python.exe'" |
        Where-Object { $_.CommandLine -like "*agent.py*" -and $_.CommandLine -like "*v3*" } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force; Write-Host "agent stopped (pid $($_.ProcessId))" }
}

if ($args[0] -eq 'restore') {
    Stop-Agent
    Disable-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue | Out-Null
    foreach ($t in $v2tasks) { Enable-ScheduledTask -TaskName $t -ErrorAction SilentlyContinue | Out-Null; Write-Host "enabled: $t" }
    Write-Host "Restored: v2 autostart and watchdog are back, v3 is off."
    exit
}

if (-not (Test-Path $pyw)) { Write-Host "ERROR: run install_v3.bat first"; exit 1 }
foreach ($t in $v2tasks) {
    if (Get-ScheduledTask -TaskName $t -ErrorAction SilentlyContinue) {
        Disable-ScheduledTask -TaskName $t | Out-Null
        Write-Host "disabled (not deleted): $t"
    }
}
$act = New-ScheduledTaskAction -Execute $pyw -Argument ('"' + (Join-Path $dir 'agent.py') + '" --morning') -WorkingDirectory $dir
$trg = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
$trg.Delay = 'PT40S'
$prn = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Highest
$set = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName $name -Action $act -Trigger $trg -Principal $prn -Settings $set -Force | Out-Null
$t = Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
if ($t) { Write-Host "OK task: $($t.Actions[0].Execute) $($t.Actions[0].Arguments)" } else { Write-Host "ERROR: task not created"; exit 1 }

Stop-Agent
Start-Process -FilePath $pyw -ArgumentList ('"' + (Join-Path $dir 'agent.py') + '"') -WorkingDirectory $dir
Start-Sleep 5
$running = Get-CimInstance Win32_Process -Filter "Name='pythonw.exe'" | Where-Object { $_.CommandLine -like "*agent.py*" }
if ($running) { Write-Host "OK: agent v3 is running (icon in the tray). Morning full cycle will run at next logon." }
else { Write-Host "ERROR: agent did not start - see $dir\v3_log.txt" }
