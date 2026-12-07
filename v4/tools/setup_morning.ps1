# Morning autostart switch (run as administrator; the bat next to the agent does this).
#   (no argument) / v4 : create task "GameLauncher v4 AGENT" (at logon, +40 s, agent.py --morning) and DISABLE the v3 task
#   v3                 : disable the v4 task and enable the v3 task again (rollback)
# Tasks are never deleted. The running agent is NOT stopped or restarted.
param([string]$To = 'v4')
$dir = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$n3 = 'GameLauncher v3 AGENT'
$n4 = 'GameLauncher v4 AGENT'

function Has($n) { [bool](Get-ScheduledTask -TaskName $n -ErrorAction SilentlyContinue) }

if ($To -eq 'v3') {
    if (-not (Has $n3)) { Write-Host "ERROR: task '$n3' does not exist"; exit 1 }
    if (Has $n4) { Disable-ScheduledTask -TaskName $n4 | Out-Null; Write-Host "disabled: $n4" }
    Enable-ScheduledTask -TaskName $n3 | Out-Null
    Write-Host "OK: morning autostart = v3 (task '$n3' enabled)"
    exit 0
}

$pyw = "$dir\.venv\Scripts\pythonw.exe"
if (-not (Test-Path $pyw)) { $pyw = "$(Split-Path -Parent $dir)\v3\.venv\Scripts\pythonw.exe" }   # v4 uses the python of v3
if (-not (Test-Path $pyw)) { Write-Host "ERROR: no $pyw"; exit 1 }
$act = New-ScheduledTaskAction -Execute $pyw -Argument ('"' + (Join-Path $dir 'agent.py') + '" --morning') -WorkingDirectory $dir
$trg = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
$trg.Delay = 'PT40S'
$prn = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Highest
$set = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName $n4 -Action $act -Trigger $trg -Principal $prn -Settings $set -Force | Out-Null
if (-not (Has $n4)) { Write-Host "ERROR: task '$n4' was not created"; exit 1 }
if (Has $n3) { Disable-ScheduledTask -TaskName $n3 | Out-Null; Write-Host "disabled (not deleted): $n3" }
$t = Get-ScheduledTask -TaskName $n4
Write-Host "OK task: $($t.Actions[0].Execute) $($t.Actions[0].Arguments)"
Write-Host "OK: morning autostart = v4. Roll back: setup_morning.bat v3"
