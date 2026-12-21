param([switch]$Remove)
$ErrorActionPreference = "Stop"
$name = "Repo Orchestrator - Sonnet PR reviews"
if ($Remove) {
    Unregister-ScheduledTask -TaskName $name -Confirm:$false
    exit
}
$python = (Get-Command pythonw.exe).Source
Get-Command claude.exe,gh.exe | Out-Null
$worker = Join-Path $PSScriptRoot 'auto_review.py'
$action = New-ScheduledTaskAction -Execute $python -Argument ('-E -s "' + $worker + '"') -WorkingDirectory $PSScriptRoot
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(10) -RepetitionInterval (New-TimeSpan -Minutes 10)
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Hours 1)
$user = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Force | Out-Null
Start-ScheduledTask -TaskName $name
