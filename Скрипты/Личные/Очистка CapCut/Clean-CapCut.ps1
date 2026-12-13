# Windows PowerShell 5.1. Preview by default; -Apply moves old versions to Recycle Bin.
[CmdletBinding(SupportsShouldProcess=$true)]
param([switch]$Apply, [switch]$Verify, [switch]$InstallWeekly, [string]$Root = "$env:LOCALAPPDATA\CapCut")
$ErrorActionPreference = 'Stop'
if ($InstallWeekly) {
    $exe = Join-Path $PSHOME 'powershell.exe'
    $arg = '-NoProfile -NonInteractive -WindowStyle Hidden -File "' + $PSCommandPath + '" -Apply -Root "' + $Root + '"'
    $action = New-ScheduledTaskAction -Execute $exe -Argument $arg
    $trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Sunday -At 12:00
    $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew
    Register-ScheduledTask -TaskName 'Andrey-CapCut-Cleanup' -Action $action -Trigger $trigger -Settings $settings -Description 'Recycle obsolete CapCut versions, keep latest two' -User ([System.Security.Principal.WindowsIdentity]::GetCurrent().Name) -RunLevel Limited -Force | Out-Null
    Write-Host 'Weekly task registered. It runs only in the user session.'
    return
}
$logDir = Join-Path $env:LOCALAPPDATA 'Andrey-CapCut-Cleanup'
New-Item -ItemType Directory -Path $logDir -Force | Out-Null
function Log([string]$Message) {
    $line = "$(Get-Date -Format s) $Message"
    Add-Content -LiteralPath (Join-Path $logDir 'cleanup.log') -Value $line -Encoding UTF8
    Write-Host $line
}
function Assert-Closed {
    if (Get-Process | Where-Object { $_.ProcessName -match 'CapCut|Jianying|CapCutUpdater' }) { throw 'CapCut or its updater is running. Skipping cleanup.' }
}
function Assert-NoLinks([string]$Path) {
    $item = Get-Item -LiteralPath $Path -Force
    if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw "Reparse point: $Path" }
}
try {
    if ($Verify) {
        $rootPath = (Get-Item -LiteralPath $Root).FullName
        $running = @(Get-Process -Name CapCut -ErrorAction SilentlyContinue | ForEach-Object { $_.Path } | Where-Object { $_ } | ForEach-Object { Split-Path $_ -Parent } | Where-Object { (Split-Path $_ -Parent) -eq $rootPath -and (Split-Path $_ -Leaf) -match '^\d+\.\d+\.\d+\.\d+
    $Root = (Get-Item -LiteralPath $Root).FullName
    Assert-NoLinks $Root
    if ((Split-Path $Root -Leaf) -ne 'CapCut' -or -not (Test-Path -LiteralPath (Join-Path $Root 'User Data') -PathType Container)) { throw 'Unexpected CapCut root; no files changed.' }
    $versions = @(Get-ChildItem -LiteralPath $Root -Directory | Where-Object { $_.Name -match '^\d+\.\d+\.\d+\.\d+$' } | Sort-Object { [version]$_.Name } -Descending)
    if ($versions.Count -lt 3) { Log 'Nothing to clean.'; return }
    # Require explicit evidence from the running-version path captured by the user.
    $marker = Join-Path $logDir 'verified-version.txt'
    $latest = $versions[0]
    if (-not (Test-Path -LiteralPath (Join-Path $latest.FullName 'CapCut.exe') -PathType Leaf)) { throw 'Newest folder does not contain CapCut.exe. No files changed.' }
    Log "Keep: $($versions[0].Name), $($versions[1].Name)"
    $old = @($versions | Select-Object -Skip 2)
    foreach ($v in $old) {
        Assert-NoLinks $v.FullName
        # Reject nested junctions/symlinks before recursive operations.
        $pending = New-Object 'System.Collections.Generic.Stack[string]'
        $pending.Push($v.FullName)
        $bytes = [long]0
        while ($pending.Count) {
            foreach ($child in Get-ChildItem -LiteralPath ($pending.Pop()) -Force) {
                if ($child.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw "Reparse point: $($child.FullName)" }
                if ($child.PSIsContainer) { $pending.Push($child.FullName) } else { $bytes += $child.Length }
            }
        }
        Log ("Candidate: {0} ({1:N2} GiB)" -f $v.Name, ($bytes / 1GB))
    }
    if (-not $Apply) { Log 'Preview only. No files changed.'; return }
    # Fail closed if the latest installation has not been verified by the user.
    if (-not (Test-Path -LiteralPath $marker) -or (Get-Content -LiteralPath $marker -Raw).Trim() -ne $latest.Name) { throw "Verify CapCut runs from $($latest.FullName), then record its folder name in $marker. No files changed." }
    Add-Type -AssemblyName Microsoft.VisualBasic
    foreach ($v in $old) {
        Assert-Closed
        Assert-NoLinks $v.FullName
        if ($PSCmdlet.ShouldProcess($v.FullName,'Move to Recycle Bin')) {
            [Microsoft.VisualBasic.FileIO.FileSystem]::DeleteDirectory($v.FullName, [Microsoft.VisualBasic.FileIO.UIOption]::OnlyErrorDialogs, [Microsoft.VisualBasic.FileIO.RecycleOption]::SendToRecycleBin, [Microsoft.VisualBasic.FileIO.UICancelOption]::ThrowException)
            Log "Recycled: $($v.Name)"
        }
    }
    Log 'Done. Disk space is reclaimed only after emptying the Recycle Bin.'
} catch {
    Log $_.Exception.Message
    exit 1
}
 } | Sort-Object -Unique)
        if ($running.Count -ne 1) { throw 'Start CapCut first; exactly one version path must be detected.' }
        $name = Split-Path $running[0] -Leaf
        Set-Content -LiteralPath (Join-Path $logDir 'verified-version.txt') -Value $name -Encoding ASCII
        Log "Verified running version: $name. Close CapCut before cleanup."
        return
    }
    Assert-Closed
    $Root = (Get-Item -LiteralPath $Root).FullName
    Assert-NoLinks $Root
    if ((Split-Path $Root -Leaf) -ne 'CapCut' -or -not (Test-Path -LiteralPath (Join-Path $Root 'User Data') -PathType Container)) { throw 'Unexpected CapCut root; no files changed.' }
    $versions = @(Get-ChildItem -LiteralPath $Root -Directory | Where-Object { $_.Name -match '^\d+\.\d+\.\d+\.\d+$' } | Sort-Object { [version]$_.Name } -Descending)
    if ($versions.Count -lt 3) { Log 'Nothing to clean.'; return }
    # Require explicit evidence from the running-version path captured by the user.
    $marker = Join-Path $logDir 'verified-version.txt'
    $latest = $versions[0]
    if (-not (Test-Path -LiteralPath (Join-Path $latest.FullName 'CapCut.exe') -PathType Leaf)) { throw 'Newest folder does not contain CapCut.exe. No files changed.' }
    Log "Keep: $($versions[0].Name), $($versions[1].Name)"
    $old = @($versions | Select-Object -Skip 2)
    foreach ($v in $old) {
        Assert-NoLinks $v.FullName
        # Reject nested junctions/symlinks before recursive operations.
        $pending = New-Object 'System.Collections.Generic.Stack[string]'
        $pending.Push($v.FullName)
        $bytes = [long]0
        while ($pending.Count) {
            foreach ($child in Get-ChildItem -LiteralPath ($pending.Pop()) -Force) {
                if ($child.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw "Reparse point: $($child.FullName)" }
                if ($child.PSIsContainer) { $pending.Push($child.FullName) } else { $bytes += $child.Length }
            }
        }
        Log ("Candidate: {0} ({1:N2} GiB)" -f $v.Name, ($bytes / 1GB))
    }
    if (-not $Apply) { Log 'Preview only. No files changed.'; return }
    # Fail closed if the latest installation has not been verified by the user.
    if (-not (Test-Path -LiteralPath $marker) -or (Get-Content -LiteralPath $marker -Raw).Trim() -ne $latest.Name) { throw "Verify CapCut runs from $($latest.FullName), then record its folder name in $marker. No files changed." }
    Add-Type -AssemblyName Microsoft.VisualBasic
    foreach ($v in $old) {
        Assert-Closed
        Assert-NoLinks $v.FullName
        if ($PSCmdlet.ShouldProcess($v.FullName,'Move to Recycle Bin')) {
            [Microsoft.VisualBasic.FileIO.FileSystem]::DeleteDirectory($v.FullName, [Microsoft.VisualBasic.FileIO.UIOption]::OnlyErrorDialogs, [Microsoft.VisualBasic.FileIO.RecycleOption]::SendToRecycleBin, [Microsoft.VisualBasic.FileIO.UICancelOption]::ThrowException)
            Log "Recycled: $($v.Name)"
        }
    }
    Log 'Done. Disk space is reclaimed only after emptying the Recycle Bin.'
} catch {
    Log $_.Exception.Message
    exit 1
}
