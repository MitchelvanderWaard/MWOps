<#
MWops launcher, stage 2. start.ps1 calls this after the update, so this file is always the
version that was just pulled.

  1. Check the tools MWops needs: Python, Git, Claude Code, and that Claude Code is signed in.
  2. Install new Python packages when requirements.txt changed.
  3. With -Remote: say which address the other device opens, and warn when Windows Firewall would stop it.
  4. Start the server in this window and open the page in the browser.
#>
param(
    [int]$Port = 8765,
    [ValidateSet('off', 'view', 'control')]
    [string]$Remote = 'off',
    [switch]$NoBrowser
)

$ErrorActionPreference = 'Continue'
$ProgressPreference = 'SilentlyContinue'
$Root = Split-Path -Parent $PSScriptRoot
$Url = "http://127.0.0.1:$Port/"
. (Join-Path $PSScriptRoot 'python.ps1')      # $MinPython, Find-Python, Get-Requirements, Get-ServerProgram

function Stop-WithMessage($text) {
    Write-Host $text -ForegroundColor Red
    Write-Host ''
    Read-Host 'Press Enter to close this window' | Out-Null
    exit 1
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

# --- 1. Tools --------------------------------------------------------------------------------
foreach ($folder in @(
        (Join-Path $env:USERPROFILE '.local\bin'),
        (Join-Path $env:ProgramFiles 'Git\cmd'),
        (Join-Path $env:LOCALAPPDATA 'Programs\Git\cmd'))) {
    if ((Test-Path $folder) -and (($env:Path -split ';') -notcontains $folder)) {
        $env:Path = "$env:Path;$folder"
    }
}

$python = Find-Python
if (-not $python) {
    Stop-WithMessage "Python $MinPython or newer was not found. Run the MWops installer again to install it."
}
if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
    Stop-WithMessage 'Git was not found. Run the MWops installer again to install it.'
}
# The program (claude.exe, or claude.cmd from npm): only that can be started with a time limit.
$claude = Get-Command claude -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $claude) {
    Write-Host 'Claude Code ("claude") was not found. The page opens, but no session can run until it is' `
        -ForegroundColor Yellow
    Write-Host 'installed. Run the MWops installer again to install it.' -ForegroundColor Yellow
} else {
    # Is Claude Code signed in? This reads what is stored on this computer; no request goes out.
    # Only a clear "no" gives a warning: an older Claude Code that cannot say, or no answer within
    # ten seconds, passes in silence.
    $statusFile = [IO.Path]::GetTempFileName()
    $errorFile = [IO.Path]::GetTempFileName()
    try {
        $check = Start-Process -FilePath $claude.Source -ArgumentList 'auth status --json' `
            -RedirectStandardOutput $statusFile -RedirectStandardError $errorFile -WindowStyle Hidden -PassThru
        if ($check.WaitForExit(10000)) {
            $status = [IO.File]::ReadAllText($statusFile, [Text.Encoding]::UTF8) | ConvertFrom-Json
            if ($status.loggedIn -eq $false) {
                Write-Host 'Claude Code is not signed in. The page opens, but no session can run until it is.' `
                    -ForegroundColor Yellow
                Write-Host 'Sign in from another PowerShell window; MWops can stay open:' -ForegroundColor Yellow
                Write-Host '  claude auth login' -ForegroundColor Yellow
            }
        } else {
            & taskkill /PID $check.Id /T /F *> $null
        }
    } catch {
    } finally {
        Remove-Item $statusFile, $errorFile -Force -ErrorAction SilentlyContinue
    }
}

# --- 2. Dependencies -------------------------------------------------------------------------
$exe = $python.Path
$requirements = Join-Path $Root 'requirements.txt'
$wanted = @(Get-Requirements $Root)
if ($wanted.Count -gt 0) {
    $venv = Join-Path $Root '.venv'
    $venvPython = Join-Path $venv 'Scripts\python.exe'
    $stampFile = Join-Path $venv 'requirements.sha256'
    $usable = $false
    if (Test-Path $venvPython) {
        & $venvPython -c 'pass' 2>$null
        $usable = ($LASTEXITCODE -eq 0)
    }
    if (-not $usable) {
        Write-Host 'Creating the Python environment (.venv)...'
        & $python.Path -m venv --clear $venv
        if ($LASTEXITCODE -ne 0) { Stop-WithMessage 'Creating the Python environment failed.' }
    }
    $hash = (Get-FileHash $requirements -Algorithm SHA256).Hash
    $installed = ''
    if (Test-Path $stampFile) { $installed = "$(Get-Content $stampFile -Raw)".Trim() }
    if ($installed -ne $hash) {
        Write-Host 'Installing new dependencies...'
        & $venvPython -m pip install --disable-pip-version-check -r $requirements
        if ($LASTEXITCODE -ne 0) {
            Stop-WithMessage 'Installing the dependencies failed. Check the internet connection and start MWops again.'
        }
        Set-Content -Path $stampFile -Value $hash -Encoding ascii
        Write-Host 'Dependencies are up to date.' -ForegroundColor Green
    }
    $exe = $venvPython
}

# --- 3. Remote access -------------------------------------------------------------------------
$script = Join-Path $Root 'harness\harness.py'
$serverArgs = @("`"$script`"", 'ui', '--port', "$Port")
if ($Remote -ne 'off') {
    # The server listens on the addresses of the real network cards only (cable, Wi-Fi), not on
    # those of a VPN. The same selection here, to show the address and to check the firewall.
    $addresses = @()
    try {
        foreach ($adapter in @(Get-NetAdapter -Physical -ErrorAction Stop | Where-Object Status -eq 'Up')) {
            foreach ($ip in @(Get-NetIPAddress -InterfaceIndex $adapter.ifIndex -AddressFamily IPv4 `
                        -ErrorAction SilentlyContinue)) {
                if ("$($ip.IPAddress)" -match '^(10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.)') {
                    $addresses += "$($ip.IPAddress)"
                }
            }
        }
    } catch { }

    Write-Host ''
    if ($addresses.Count -eq 0) {
        Write-Host 'Remote access: no cable or Wi-Fi connection to a home network was found, so MWops starts' `
            -ForegroundColor Yellow
        Write-Host 'for this computer only.' -ForegroundColor Yellow
    } else {
        $serverArgs += @('--lan', $Remote)
        $rights = 'the other device can only watch'
        if ($Remote -eq 'control') { $rights = 'the other device can also use the buttons' }
        Write-Host "Remote access is on: $rights." -ForegroundColor Cyan
        foreach ($address in $addresses) { Write-Host "  On the other device, open:  http://${address}:$Port/" }
        Write-Host '  The first device that opens the page is paired; after that no other device gets an answer.'
        Write-Host '  The connection is plain http: use this only on a network you trust.'

        # The firewall rule is for this port and for the Python that listens on it. The check only
        # reads: it says what is wrong and which command repairs it.
        try {
            & (Join-Path $PSScriptRoot 'firewall.ps1') -Check -Port $Port -Program (Get-ServerProgram $exe)
        } catch { }
    }
}

# --- 4. Server and browser -------------------------------------------------------------------
Write-Host ''
Write-Host "Starting MWops on $Url (Python $($python.Version))"
Write-Host 'Keep this window open while you use MWops. Closing it stops the server.'
Write-Host ''

$server = Start-Process -FilePath $exe -ArgumentList $serverArgs `
    -WorkingDirectory $Root -NoNewWindow -PassThru
$null = $server.Handle      # keeps the exit code readable after the process ends

$deadline = (Get-Date).AddSeconds(30)
$up = $false
while (-not $server.HasExited -and (Get-Date) -lt $deadline) {
    if (Test-Port) { $up = $true; break }
    Start-Sleep -Milliseconds 250
}
if ($up) {
    if (-not $NoBrowser) { Start-Process $Url }
} elseif (-not $server.HasExited) {
    Write-Host "The server has not answered after 30 seconds. Open $Url yourself once it is ready." `
        -ForegroundColor Yellow
}

$server.WaitForExit()
$code = $server.ExitCode
if ($code -ne 0) {
    Write-Host ''
    Write-Host "The server stopped (exit code $code)." -ForegroundColor Red
    Read-Host 'Press Enter to close this window' | Out-Null
}
exit $code
