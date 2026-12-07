# One-time setup (admin): task "GameLauncher v4 RESTART" (no trigger, highest privileges) + desktop shortcut "Agent v4".
$dir = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$pyw = "$dir\.venv\Scripts\pythonw.exe"
if (-not (Test-Path $pyw)) { $pyw = "$(Split-Path -Parent $dir)\v3\.venv\Scripts\pythonw.exe" }   # v4 - питон v3
$name = 'GameLauncher v4 RESTART'
if (-not (Test-Path $pyw)) { Write-Host "ERROR: no $pyw"; exit 1 }
$act = New-ScheduledTaskAction -Execute $pyw -Argument ('"' + "$dir\tools\restart_agent.pyw" + '"') -WorkingDirectory $dir
$prn = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Highest
$set = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 2) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName $name -Action $act -Principal $prn -Settings $set -Force | Out-Null
if (Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue) { Write-Host "OK task: $name" } else { Write-Host "ERROR: task not created"; exit 1 }
$desk = [Environment]::GetFolderPath('Desktop')
$ws = New-Object -ComObject WScript.Shell
$lnk = $ws.CreateShortcut((Join-Path $desk 'Agent v4.lnk'))
$lnk.TargetPath = "$env:WINDIR\System32\wscript.exe"
$lnk.Arguments = '"' + "$dir\tools\restart_agent.vbs" + '"'
$lnk.WorkingDirectory = $dir
$lnk.IconLocation = "$env:WINDIR\System32\shell32.dll,137"
$lnk.Description = 'Start games agent v4 (stops v3)'
$lnk.Save()
Write-Host "OK shortcut: $(Join-Path $desk 'Agent v4.lnk')"
Write-Host "OK: v4 is set up but NOT started (v3 keeps working). Start v4 with the 'Agent v4' shortcut, back to v3 - 'Agent v3'."
