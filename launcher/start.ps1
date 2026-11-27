<#
MWops launcher, stage 1. This is what the shortcuts run.

  1. If MWops is already running, only open the page.
  2. Otherwise pull the latest version from git.
  3. Hand over to launch.ps1, which is read after the pull and so is always the new version.

Keep this file small and stable. PowerShell reads it completely before running it, so an update
can replace it safely, but a change here only takes effect at the start after the update.
#>
param(
    [int]$Port = 8765,
    [ValidateSet('off', 'view', 'control')]
    [string]$Remote = 'off',      # remote access on the home network: watch only, or also use the buttons
    [switch]$NoBrowser,
    [switch]$NoUpdate
)

$ErrorActionPreference = 'Continue'
$ProgressPreference = 'SilentlyContinue'
$Root = Split-Path -Parent $PSScriptRoot
$Url = "http://127.0.0.1:$Port/"
$Title = 'MWops'
if ($Remote -ne 'off') { $Title = 'MWops (remote)' }
try { $Host.UI.RawUI.WindowTitle = $Title } catch { }

function Wait-BeforeClose {
    Write-Host ''
    Read-Host 'Press Enter to close this window' | Out-Null
}

function Test-Port {
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $attempt = $client.BeginConnect('127.0.0.1', $Port, $null, $null)
        if (-not $attempt.AsyncWaitHandle.WaitOne(500)) { return $false }
        $client.EndConnect($attempt)
        return $true
    } catch {
        return $false
    } finally {
        $client.Close()
    }
}

function Test-MWopsPage {
    # The page of the harness carries " - harness" in its title.
    try {
        $response = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 5
        return ($response.Content -match '- harness</title>')
    } catch {
        return $false
    }
}

function Get-RunningJobs {
    # Sessions the page started keep running after its window is closed. They read the code on
    # disk, so an update has to wait for them.
    $needle = (Join-Path $Root 'harness\harness.py').ToLower()
    try {
        @(Get-CimInstance Win32_Process -Filter "Name like 'python%'" -ErrorAction Stop |
            Where-Object { $_.CommandLine -and $_.CommandLine.ToLower().Replace('/', '\').Contains($needle) })
    } catch {
        @()
    }
}

# Tools installed a moment ago are not always on the PATH of a window opened from a shortcut.
foreach ($folder in @(
        (Join-Path $env:USERPROFILE '.local\bin'),
        (Join-Path $env:ProgramFiles 'Git\cmd'),
        (Join-Path $env:LOCALAPPDATA 'Programs\Git\cmd'))) {
    if ((Test-Path $folder) -and (($env:Path -split ';') -notcontains $folder)) {
        $env:Path = "$env:Path;$folder"
    }
}

Write-Host 'MWops' -ForegroundColor Cyan

if (Test-Port) {
    if (Test-MWopsPage) {
        Write-Host "MWops is already running. Opening $Url"
        if (-not $NoBrowser) { Start-Process $Url }
        if ($Remote -ne 'off') {
            # With remote access the server also listens on an address other than this machine's own.
            $open = @(Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue |
                Where-Object { $_.LocalAddress -notin '127.0.0.1', '::1' })
            if ($open.Count -eq 0) {
                Write-Host 'It was started without remote access. To turn that on, close the other MWops window' `
                    -ForegroundColor Yellow
                Write-Host 'and use this shortcut again.' -ForegroundColor Yellow
                Wait-BeforeClose
                exit 0
            }
        }
        Start-Sleep -Seconds 2
        exit 0
    }
    Write-Host "Port $Port is in use by another program, so MWops cannot start there." -ForegroundColor Red
    Write-Host 'Close that program, or start MWops on another port:'
    $again = "  powershell -ExecutionPolicy Bypass -File `"$PSCommandPath`" -Port 8770"
    if ($Remote -ne 'off') { $again += " -Remote $Remote" }
    Write-Host $again
    Wait-BeforeClose
    exit 1
}

if ($NoUpdate) {
    Write-Host 'Update skipped (-NoUpdate).'
} elseif (-not (Test-Path (Join-Path $Root '.git'))) {
    Write-Host 'This folder is not a git checkout, so there is nothing to update.' -ForegroundColor Yellow
} elseif (-not (Get-Command git -ErrorAction SilentlyContinue)) {
    Write-Host 'Git was not found, so the update is skipped. Run the MWops installer again to install it.' `
        -ForegroundColor Yellow
} else {
    $jobs = @(Get-RunningJobs)      # @(): one process on its own has no Count in Windows PowerShell 5.1
    if ($jobs.Count -gt 0) {
        Write-Host 'Update skipped: MWops jobs from an earlier start are still running.' -ForegroundColor Yellow
    } else {
        Write-Host 'Checking for updates...'
        $before = "$(& git -C $Root rev-parse HEAD 2>$null)"
        $output = & git -C $Root -c http.lowSpeedLimit=1000 -c http.lowSpeedTime=20 pull --ff-only 2>&1
        if ($LASTEXITCODE -ne 0) {
            Write-Host 'The update did not succeed; starting the installed version.' -ForegroundColor Yellow
            foreach ($line in $output) {
                # An empty line on stderr arrives as an error record without a message.
                $text = "$line"
                if ($text.Trim() -and $text -notmatch 'RemoteException$') {
                    Write-Host "  $text" -ForegroundColor DarkGray
                }
            }
        } else {
            $after = "$(& git -C $Root rev-parse HEAD 2>$null)"
            if ($before -ne $after) {
                $subject = "$(& git -C $Root log -1 --format=%s 2>$null)"
                Write-Host ("Updated to {0}: {1}" -f $after.Substring(0, [Math]::Min(7, $after.Length)), $subject) `
                    -ForegroundColor Green
            } else {
                Write-Host 'Already up to date.'
            }
        }
    }
}

& (Join-Path $PSScriptRoot 'launch.ps1') -Port $Port -Remote $Remote -NoBrowser:$NoBrowser
exit $LASTEXITCODE
