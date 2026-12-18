# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
#
# Starts every GitHub Actions runner of this computer for a signed release (docs/CODE_SIGNING.md): each folder
# C:\actions-runner, C:\actions-runner-2, ... that holds a configured runner gets its run.cmd started in a window of
# its own. Two runners let the Windows build and the Windows Presenter jobs run at the same time.
# On a CPU with performance and efficiency cores the runners, and every build step they start, are limited to the
# performance cores (user, 2026-12-05: the Windows app build is the slowest job and was running on efficiency cores;
# each job needs about one core, so the two never compete). Their priority stays normal.
#
# Then it waits and closes them again (user, 2026-11-28): once a Release run that was unfinished when the runners
# started, or came later, has finished and no runner is busy, it stops the runners, which closes their windows. Without any Release run within
# -WaitForReleaseMinutes it closes them too. It needs the GitHub CLI (gh), logged in. Ctrl+C in this window stops the
# waiting and leaves the runners open; -KeepOpen does the same from the start.
#
#   pwsh packaging/start_signing_runners.ps1                  # start, wait for the release, close
#   pwsh packaging/start_signing_runners.ps1 -KeepOpen        # start only (close the windows yourself)
#   pwsh packaging/start_signing_runners.ps1 -StopOnly        # close running runners now
param(
    [switch] $KeepOpen,
    [switch] $StopOnly,
    [int] $WaitForReleaseMinutes = 120,
    [string] $Repository = 'SlideMage/SlideMage'
)
$ErrorActionPreference = 'Stop'

function Stop-Runners {
    # The listener of each runner folder and the run.cmd window around it.
    $listeners = Get-Process Runner.Listener -ErrorAction SilentlyContinue |
        Where-Object { $_.Path -like 'C:\actions-runner*' }
    $windows = Get-CimInstance Win32_Process |
        Where-Object { $_.Name -eq 'cmd.exe' -and $_.CommandLine -match 'actions-runner' }
    foreach ($listener in $listeners) { Stop-Process -Id $listener.Id -Force -ErrorAction SilentlyContinue }
    Start-Sleep -Seconds 2
    foreach ($window in $windows) { Stop-Process -Id $window.ProcessId -Force -ErrorAction SilentlyContinue }
    Write-Host "closed $(@($listeners).Count) runner(s)"
}

function Get-PerformanceCoreMask {
    # The affinity mask (hex) of the logical processors with the highest efficiency class, i.e. the performance cores
    # of a hybrid CPU (processor group 0); $null when every core is of one class, so the runners keep all of them.
    Add-Type -ErrorAction SilentlyContinue -TypeDefinition @'
using System; using System.Runtime.InteropServices; using System.Collections.Generic;
public static class SlideMageCores {
    [DllImport("kernel32.dll", SetLastError = true)]
    static extern bool GetLogicalProcessorInformationEx(int relation, IntPtr buffer, ref uint length);
    // (efficiency class, group-0 affinity mask) of each physical core (RelationProcessorCore = 0).
    public static List<KeyValuePair<int, long>> Cores() {
        var cores = new List<KeyValuePair<int, long>>();
        uint length = 0;
        GetLogicalProcessorInformationEx(0, IntPtr.Zero, ref length);
        IntPtr buffer = Marshal.AllocHGlobal((int)length);
        try {
            if (!GetLogicalProcessorInformationEx(0, buffer, ref length)) return cores;
            for (long offset = 0; offset < length;) {
                IntPtr entry = new IntPtr(buffer.ToInt64() + offset);
                int size = Marshal.ReadInt32(entry, 4);
                int efficiencyClass = Marshal.ReadByte(entry, 9);
                long mask = Marshal.ReadInt64(entry, 32);           // PROCESSOR_RELATIONSHIP.GroupMask[0].Mask
                short group = Marshal.ReadInt16(entry, 40);
                if (group == 0) cores.Add(new KeyValuePair<int, long>(efficiencyClass, mask));
                offset += size;
            }
        } finally { Marshal.FreeHGlobal(buffer); }
        return cores;
    }
}
'@
    $cores = [SlideMageCores]::Cores()
    if (-not $cores.Count) { return $null }
    $best = ($cores | Measure-Object -Property Key -Maximum).Maximum
    if (-not ($cores | Where-Object { $_.Key -ne $best })) { return $null }
    $mask = [long]0
    foreach ($core in $cores | Where-Object { $_.Key -eq $best }) { $mask = $mask -bor $core.Value }
    return $mask.ToString('X')
}

if ($StopOnly) { Stop-Runners; return }

$folders = Get-ChildItem C:\ -Directory -Filter 'actions-runner*' |
    Where-Object { Test-Path (Join-Path $_.FullName '.runner') } | Sort-Object Name
if (-not $folders) { throw 'No configured runner in C:\actions-runner* (docs/CODE_SIGNING.md, "Runner").' }

$certificate = Get-ChildItem Cert:\CurrentUser\My | Where-Object { $_.Subject -like '*Open Source Developer*' }
if (-not $certificate) {
    Write-Warning 'The signing certificate is not visible: log in to SimplySign Desktop first, or the signing steps fail.'
}
# The runners inherit this process's environment. Started from PowerShell 7, PSModulePath names PowerShell 7's
# modules, and the Windows PowerShell 5.1 that actions/setup-python unpacks with then loads PowerShell 7's
# Microsoft.PowerShell.Archive and fails ("Expand-Archive ... MethodCountCouldNotFindBest", found 2026-11-28). So the
# runners get the computer's and the user's own module path, as a fresh login has it.
# Only for the runners: this script's own waiting loop needs PowerShell 7's modules (ConvertFrom-Json), so the path is
# put back right after (v0.18.8's release: the loop failed silently and the runners never closed).
$ownModulePath = $env:PSModulePath
$env:PSModulePath = @([Environment]::GetEnvironmentVariable('PSModulePath', 'User'),
                      [Environment]::GetEnvironmentVariable('PSModulePath', 'Machine')) -ne $null -join ';'
$affinity = Get-PerformanceCoreMask
$started = (Get-Date).ToUniversalTime()
# The Release runs that count are those unfinished at any look (a tag pushed before this script started, or a
# re-run, which keeps its old id) and those newer than the newest finished one now, by run id: not by time, because this
# computer's clock and GitHub's can differ (2026-12-05: Key18Pro's ran 129 s fast, the run of v1.2.2-beta.1 looked
# older than the runners and the runners never closed). Without gh, $baseline stays $null and the wait below ends.
$baseline = $null
if (Get-Command gh -ErrorAction SilentlyContinue) {
    try {
        $finished = @(gh run list -R $Repository --workflow release.yml --status completed --limit 1 --json databaseId |
            ConvertFrom-Json)
        $baseline = if ($finished) { [long]$finished[0].databaseId } else { [long]0 }
    } catch {
        Write-Warning "Could not read the newest Release run; runs from the last 10 minutes count instead: $_"
    }
}
try {
    foreach ($folder in $folders) {
        $runCmd = Join-Path $folder.FullName 'run.cmd'
        if ($affinity) {
            # cmd's start /affinity sets the mask before run.cmd runs; the listener and the job steps inherit it.
            # The full path keeps 'actions-runner' in the window's command line, which Stop-Runners looks for.
            Start-Process -FilePath cmd.exe -WorkingDirectory $folder.FullName -WindowStyle Hidden `
                -ArgumentList '/c', 'start', '""', '/affinity', $affinity, '/d', "`"$($folder.FullName)`"", "`"$runCmd`""
            Write-Host "started $($folder.Name) on the performance cores (affinity 0x$affinity)"
        } else {
            Start-Process -FilePath $runCmd -WorkingDirectory $folder.FullName
            Write-Host "started $($folder.Name)"
        }
    }
} finally {
    $env:PSModulePath = $ownModulePath
}
if ($KeepOpen) { return }
if (-not (Get-Command gh -ErrorAction SilentlyContinue)) {
    Write-Warning 'gh (GitHub CLI) is not installed: the runners stay open; close their windows after the release.'
    return
}

Write-Host "Waiting for a Release run of $Repository; the runners close when it is done (Ctrl+C: leave them open)."
$deadline = $started.AddMinutes($WaitForReleaseMinutes)
$seen = $false
$failures = 0
while ($true) {
    Start-Sleep -Seconds 30
    try {
        $runs = gh run list -R $Repository --workflow release.yml --limit 10 --json databaseId,status,createdAt |
            ConvertFrom-Json
        $busy = gh api "repos/$Repository/actions/runners" --jq '[.runners[] | select(.busy)] | length'
        $failures = 0
    } catch {
        # GitHub unreachable for a moment: ask again, but say so, and give up waiting after ten tries in a row.
        $failures++
        Write-Warning "Could not read the Release runs ($failures): $_"
        if ($failures -ge 10) {
            Write-Warning 'Giving up waiting: the runners stay open; close them with -StopOnly after the release.'
            return
        }
        continue
    }
    $ours = @($runs | Where-Object {
        if ($_.status -ne 'completed') { $true }
        elseif ($null -ne $baseline) { [long]$_.databaseId -gt $baseline }
        else { ([datetime]$_.createdAt).ToUniversalTime() -ge $started.AddMinutes(-10) } })
    if ($ours) { $seen = $true }
    $open = @($ours | Where-Object { $_.status -ne 'completed' })
    if ($seen -and -not $open -and [int]$busy -eq 0) {
        Write-Host "Release run(s) $(($ours.databaseId) -join ', ') finished."
        Stop-Runners
        return
    }
    if (-not $seen -and (Get-Date).ToUniversalTime() -gt $deadline) {
        Write-Host "No Release run within $WaitForReleaseMinutes minutes."
        Stop-Runners
        return
    }
}
