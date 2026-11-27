<#
.SYNOPSIS
    Installs MWops on Windows: the tools it needs, the code, and shortcuts if you want them.

.DESCRIPTION
    Run it from PowerShell:

        irm https://raw.githubusercontent.com/MitchelvanderWaard/MWOps/main/install.ps1 | iex

    It asks before it installs anything. Running it again repairs or updates an existing
    installation; nothing in an existing install folder is deleted.

    What it does:
      1. Installs Git, Python and Claude Code when they are missing.
      2. Clones MWops into a folder of your choice (default: MWops in your user folder).
      3. Creates a Desktop and a Start menu shortcut, each only if you say yes.
      4. Sets up remote access if you say yes: a second shortcut, "MWops (remote)", and one rule in
         Windows Firewall (Windows asks for administrator rights for that rule only).
      5. Tests Claude Code: is it signed in (it offers to sign in when not), and does it answer one
         short test question. A failed test is a warning; the installation stays. With the answer
         it shows how much of your plan limits is left and when they reset.
      6. Offers to start MWops.

    Settings, as parameters when you run the file, or as environment variables with irm | iex:
      -RepoUrl / $env:MWOPS_REPO      where to clone from
      -InstallDir / $env:MWOPS_DIR    where to install
      -Shortcuts ask|both|desktop|startmenu|none
      -Remote ask|no|view|control     remote access: only watch (view) or also use the buttons (control)
      -NoFirewall                     set up remote access without changing Windows Firewall
      -NoClaudeTest                   do not ask Claude the test question (the sign-in is still checked)
      -NoPrompt                       take every default without asking
      -NoStart                        do not start MWops at the end
#>
param(
    [string]$RepoUrl = $env:MWOPS_REPO,
    [string]$InstallDir = $env:MWOPS_DIR,
    [ValidateSet('ask', 'both', 'desktop', 'startmenu', 'none')]
    [string]$Shortcuts = 'ask',
    [ValidateSet('ask', 'no', 'view', 'control')]
    [string]$Remote = 'ask',
    [string]$DesktopDir = [Environment]::GetFolderPath('Desktop'),
    [string]$StartMenuDir = [Environment]::GetFolderPath('Programs'),
    [switch]$NoFirewall,
    [switch]$NoClaudeTest,
    [switch]$NoPrompt,
    [switch]$NoStart
)

function Install-MWops {
    # No 'exit' anywhere in this file: with irm | iex that would close the user's own window.
    $ErrorActionPreference = 'Stop'
    $ProgressPreference = 'SilentlyContinue'
    $MinPython = [version]'3.14'      # the oldest Python the harness has been run on; keep equal to launcher\python.ps1
    $PythonPackage = 'Python.Python.3.14'
    $DefaultRepoUrl = 'https://github.com/MitchelvanderWaard/MWOps.git'

    function Step($text) {
        Write-Host ''
        Write-Host "== $text" -ForegroundColor Cyan
    }

    function Confirm-Step($question, $default = $true) {
        if ($NoPrompt) { return $default }
        $hint = '[y/N]'
        if ($default) { $hint = '[Y/n]' }
        while ($true) {
            $answer = "$(Read-Host "$question $hint")".Trim().ToLower()
            if ($answer -eq '') { return $default }
            if ($answer -in 'y', 'yes') { return $true }
            if ($answer -in 'n', 'no') { return $false }
        }
    }

    function Update-SessionPath {
        # A tool installed a moment ago is on the PATH of new windows only. Add what is registered
        # now, and the folders the installers use, to this window.
        $folders = @()
        foreach ($scope in 'Machine', 'User') {
            $value = [Environment]::GetEnvironmentVariable('Path', $scope)
            if ($value) { $folders += $value.Split(';') }
        }
        $folders += (Join-Path $env:USERPROFILE '.local\bin')
        $folders += (Join-Path $env:ProgramFiles 'Git\cmd')
        $folders += (Join-Path $env:LOCALAPPDATA 'Programs\Git\cmd')
        $current = $env:Path -split ';'
        foreach ($folder in $folders) {
            $folder = [Environment]::ExpandEnvironmentVariables("$folder").TrimEnd('\')
            if ($folder -and (Test-Path $folder) -and ($current -notcontains $folder) -and
                    ($current -notcontains "$folder\")) {
                $env:Path = "$env:Path;$folder"
                $current += $folder
            }
        }
    }

    function Get-PythonInfo($exe, $prefix) {
        # Path and version of one interpreter, or nothing. The Microsoft Store placeholder named
        # python.exe prints no version and falls out here.
        $ErrorActionPreference = 'Continue'
        try {
            $code = "import sys; print('.'.join(map(str, sys.version_info[:3])) + '|' + sys.executable)"
            $out = & $exe @prefix -c $code 2>$null
            if ($LASTEXITCODE -eq 0 -and "$out" -match '^(\d+\.\d+\.\d+)\|(.+)$') {
                return [pscustomobject]@{ Version = [version]$Matches[1]; Path = $Matches[2].Trim() }
            }
        } catch { }
        return $null
    }

    function Find-Python {
        # The newest Python that is new enough.
        $found = @()
        if (Get-Command py -ErrorAction SilentlyContinue) { $found += Get-PythonInfo 'py' @('-3') }
        foreach ($name in 'python', 'python3') {
            if (Get-Command $name -ErrorAction SilentlyContinue) { $found += Get-PythonInfo $name @() }
        }
        foreach ($pattern in @(
                (Join-Path $env:LOCALAPPDATA 'Programs\Python\Python3*\python.exe'),
                (Join-Path $env:ProgramFiles 'Python3*\python.exe'))) {
            foreach ($file in @(Get-Item $pattern -ErrorAction SilentlyContinue)) {
                $found += Get-PythonInfo $file.FullName @()
            }
        }
        $found | Where-Object { $_ -and $_.Version -ge $MinPython } | Sort-Object Version -Descending |
            Select-Object -First 1
    }

    function Find-Claude {
        # The program (claude.exe, or claude.cmd from npm), not a claude.ps1 beside it: only a
        # program can be started in a window of its own.
        $command = Get-Command claude -CommandType Application -ErrorAction SilentlyContinue |
            Select-Object -First 1
        if ($command) { return $command.Source }
        $local = Join-Path $env:USERPROFILE '.local\bin\claude.exe'
        if (Test-Path $local) { return $local }
        return $null
    }

    function Invoke-Claude($claude, $arguments, $seconds) {
        # Runs Claude Code without a window and with a time limit. Gives what it printed and its
        # exit code; the exit code is empty when the time ran out.
        $ErrorActionPreference = 'Continue'
        $out = [IO.Path]::GetTempFileName()
        $err = [IO.Path]::GetTempFileName()
        # An empty folder to run in, so that no project settings come along.
        $folder = Join-Path ([IO.Path]::GetTempPath()) 'mwops-claude-test'
        try {
            New-Item -ItemType Directory -Force -Path $folder | Out-Null
            $process = Start-Process -FilePath $claude -ArgumentList $arguments -WorkingDirectory $folder `
                -RedirectStandardOutput $out -RedirectStandardError $err -WindowStyle Hidden -PassThru
            $null = $process.Handle      # keeps the exit code readable after the process ends
            $code = $null
            if ($process.WaitForExit($seconds * 1000)) {
                $code = $process.ExitCode
            } else {
                & taskkill /PID $process.Id /T /F *> $null
            }
            return [pscustomobject]@{
                ExitCode = $code
                Output   = "$([IO.File]::ReadAllText($out, [Text.Encoding]::UTF8))"
                Error    = "$([IO.File]::ReadAllText($err, [Text.Encoding]::UTF8))"
            }
        } catch {
            return [pscustomobject]@{ ExitCode = 1; Output = ''; Error = "$($_.Exception.Message)" }
        } finally {
            Remove-Item $out, $err -Force -ErrorAction SilentlyContinue
        }
    }

    function Get-ClaudeSignIn($claude) {
        # 'yes', 'no', or 'unknown' when this Claude Code cannot say (an older version, for example).
        # Only reads what is stored on this computer: no request goes out.
        $run = Invoke-Claude $claude 'auth status --json' 30
        try {
            $status = $run.Output | ConvertFrom-Json
            if ($status.loggedIn -eq $true) { return 'yes' }
            if ($status.loggedIn -eq $false) { return 'no' }
        } catch { }
        return 'unknown'
    }

    function Test-ClaudeAnswer($claude) {
        # One real question, asked the way MWops starts its sessions (claude -p). Only this shows
        # that the sign-in, the plan or credit and the connection work together. Gives Problem:
        # an empty text when Claude answered, otherwise the reason; and Stream: everything Claude
        # Code reported, one JSON message per line, which includes the state of the plan limits.
        $run = Invoke-Claude $claude ('-p "Reply with the single word READY." --model haiku ' +
            '--output-format stream-json --verbose --no-session-persistence --strict-mcp-config ' +
            '--disable-slash-commands') 120
        if ($null -eq $run.ExitCode) {
            return [pscustomobject]@{ Problem = 'there was no answer within two minutes.'; Stream = '' }
        }
        $answer = $null
        foreach ($line in ($run.Output -split "`n")) {
            if ($line -match '"type"\s*:\s*"result"') {
                try { $answer = $line | ConvertFrom-Json } catch { }
            }
        }
        if ($run.ExitCode -eq 0 -and $answer -and -not $answer.is_error -and "$($answer.result)".Trim()) {
            return [pscustomobject]@{ Problem = ''; Stream = $run.Output }
        }
        $reason = ''
        if ($answer) { $reason = "$($answer.result)" }
        if (-not $reason.Trim()) { $reason = "$($run.Error)" }
        if (-not $reason.Trim()) { $reason = "$($run.Output)" }
        $reason = ($reason -replace '\s+', ' ').Trim()
        if ($reason.Length -gt 300) { $reason = $reason.Substring(0, 300) + '...' }
        if (-not $reason) { $reason = "Claude Code stopped with exit code $($run.ExitCode)." }
        return [pscustomobject]@{ Problem = $reason; Stream = '' }
    }

    function Show-PlanLimits($pythonExe, $installDir, $stream) {
        # What Claude Code reported about the plan limits along with the test question: per window
        # how much is left and when it resets. MWops reads the report and keeps it, so its page
        # shows the same from the first start. Says nothing when there is no report (an API key
        # has no plan limits) or when this version of MWops cannot read it.
        $ErrorActionPreference = 'Continue'
        $file = [IO.Path]::GetTempFileName()
        try {
            [IO.File]::WriteAllText($file, "$stream", (New-Object Text.UTF8Encoding $false))
            $json = & $pythonExe (Join-Path $installDir 'harness\harness.py') limits --from $file --json 2>$null
            if ($LASTEXITCODE -ne 0) { return }
            $state = "$json" | ConvertFrom-Json
            $now = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
            foreach ($window in @($state.windows)) {
                # Only what was measured just now, not what an earlier session left behind.
                if ($null -eq $window.left -or ($now - $window.at) -gt 300) { continue }
                $resets = ''
                if ($window.resets) {
                    $resets = ', resets ' + [DateTimeOffset]::FromUnixTimeSeconds($window.resets).LocalDateTime.ToString(
                        'ddd d MMM HH:mm', [Globalization.CultureInfo]::InvariantCulture)
                }
                Write-Host "  Plan limit, $("$($window.label)".ToLower()): $($window.left)% left$resets"
            }
        } catch {
        } finally {
            Remove-Item $file -Force -ErrorAction SilentlyContinue
        }
    }

    function Install-WithWinget($name, $id) {
        if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
            throw ("$name is missing and winget is not available to install it. Install 'App Installer' from " +
                "the Microsoft Store, or install $name yourself, and run this installer again.")
        }
        if (-not (Confirm-Step ("$name is not installed. Install it now with winget? " +
                    "This accepts the license terms of the $name package."))) {
            throw "$name is required. Install it and run this installer again."
        }
        $ErrorActionPreference = 'Continue'
        & winget install --id $id --exact --source winget --accept-package-agreements --accept-source-agreements |
            Out-Host
        Update-SessionPath
    }

    function Invoke-Git {
        # Git writes progress to stderr; that must not count as an error here.
        $ErrorActionPreference = 'Continue'
        foreach ($line in @(& git @args 2>&1)) {
            # An empty line on stderr arrives as an error record without a message.
            $text = "$line"
            if ($text.Trim() -and $text -notmatch 'RemoteException$') { Write-Host "  $text" }
        }
        return $LASTEXITCODE
    }

    function Get-FolderProblem($dir) {
        # Why MWops cannot be installed in this folder, or nothing when it can. Found here, before
        # the download, so that the answer is a sentence and not an error from git halfway.
        if (Test-Path (Join-Path $dir '.git')) { return $null }      # an installation: it is updated
        if (Test-Path $dir -PathType Leaf) { return "$dir is a file, not a folder." }
        foreach ($root in $env:SystemRoot, $env:ProgramFiles, ${env:ProgramFiles(x86)}) {
            if ($root -and "$dir\".StartsWith("$($root.TrimEnd('\'))\", [StringComparison]::OrdinalIgnoreCase)) {
                return ("$dir is inside a folder of Windows itself. MWops writes your projects and tickets in " +
                    'its folder and needs a place it may write without administrator rights.')
            }
        }
        if (Test-Path $dir) {
            if (@(Get-ChildItem -Force $dir).Count -gt 0) {
                return "The folder $dir exists and is not an MWops installation."
            }
        }
        try {
            # The folder itself stays: git downloads into an empty folder.
            New-Item -ItemType Directory -Force -Path $dir | Out-Null
            $probe = Join-Path $dir '.mwops-write-test'
            [IO.File]::WriteAllText($probe, '')
            Remove-Item $probe -Force
        } catch {
            return "Windows does not allow writing in $dir."
        }
        return $null
    }

    function New-Shortcut($folder, $startScript, $workingDir, $name = 'MWops', $extra = '',
            $description = 'Start MWops: update, start the server and open the page') {
        if (-not (Test-Path $folder)) { New-Item -ItemType Directory -Force -Path $folder | Out-Null }
        $path = Join-Path $folder "$name.lnk"
        $shell = New-Object -ComObject WScript.Shell
        $link = $shell.CreateShortcut($path)
        $link.TargetPath = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
        $link.Arguments = "-NoProfile -ExecutionPolicy Bypass -File `"$startScript`" $extra".Trim()
        $link.WorkingDirectory = $workingDir
        $link.Description = $description
        $link.Save()
        return $path
    }

    function Get-PublicNetworks {
        # The cable or Wi-Fi networks this computer is on that Windows marks as Public.
        $names = @()
        try {
            foreach ($adapter in @(Get-NetAdapter -Physical -ErrorAction Stop | Where-Object Status -eq 'Up')) {
                $net = Get-NetConnectionProfile -InterfaceIndex $adapter.ifIndex -ErrorAction SilentlyContinue
                if ($net -and "$($net.NetworkCategory)" -eq 'Public') { $names += "$($net.Name)" }
            }
        } catch { }
        return $names
    }

    # ------------------------------------------------------------------------------------------
    Write-Host 'MWops installer' -ForegroundColor Cyan

    if ($env:OS -ne 'Windows_NT') { throw 'This installer is for Windows.' }
    if (-not $RepoUrl) { $RepoUrl = $DefaultRepoUrl }
    if ($RepoUrl -match '/OWNER/') {
        throw ('This installer does not know yet where MWops is published. Set $env:MWOPS_REPO to the address ' +
            'of the git repository and run it again.')
    }
    try { [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor 3072 } catch { }
    Update-SessionPath

    # --- 1. Tools -----------------------------------------------------------------------------
    Step 'Git'
    if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
        Install-WithWinget 'Git' 'Git.Git'
        if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
            throw 'Git was not found after the installation. Open a new PowerShell window and run this installer again.'
        }
    }
    Write-Host "Found: $("$(& git --version)".Trim())"

    Step 'Python'
    $python = Find-Python
    if (-not $python) {
        Install-WithWinget "Python $MinPython" $PythonPackage
        $python = Find-Python
        if (-not $python) {
            throw ("Python $MinPython or newer was not found after the installation. Open a new PowerShell " +
                'window and run this installer again.')
        }
    }
    Write-Host "Found: Python $($python.Version) at $($python.Path)"

    Step 'Claude Code'
    $claude = Find-Claude
    if (-not $claude) {
        if (Confirm-Step ('Claude Code is not installed. Install it now? This downloads and runs the official ' +
                    'installer from https://claude.ai/install.ps1.')) {
            # In its own process, so that nothing the other installer does can end this one.
            $ErrorActionPreference = 'Continue'
            & (Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe') -NoProfile `
                -ExecutionPolicy Bypass -Command 'irm https://claude.ai/install.ps1 | iex' | Out-Host
            $ErrorActionPreference = 'Stop'
            Update-SessionPath
            $claude = Find-Claude
        }
    }
    if ($claude) {
        Write-Host "Found: $claude"
    } else {
        Write-Host 'Claude Code is not installed. MWops will open, but no session can run until it is.' `
            -ForegroundColor Yellow
        Write-Host 'Install it later with:  irm https://claude.ai/install.ps1 | iex' -ForegroundColor Yellow
    }

    # --- 2. The code --------------------------------------------------------------------------
    Step 'MWops'
    if ($InstallDir) {
        # Given as a parameter or in $env:MWOPS_DIR: a relative path counts from the current folder.
        $InstallDir = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($InstallDir)
        $problem = Get-FolderProblem $InstallDir
        if ($problem) { throw "$problem Choose another folder." }
    } else {
        $InstallDir = Join-Path $env:USERPROFILE 'MWops'
        if ($NoPrompt) {
            $problem = Get-FolderProblem $InstallDir
            if ($problem) { throw "$problem Choose another folder with -InstallDir or `$env:MWOPS_DIR." }
        } else {
            Write-Host 'Your projects, tickets and run logs are kept in this folder too, so pick a place you can find.'
            Write-Host 'Press Enter to use the folder between the brackets, or type the full path of another folder.'
            $tries = 0
            while ($true) {
                $tries++
                if ($tries -gt 10) { throw 'No usable install folder was given.' }
                $answer = "$(Read-Host "Install folder [$InstallDir]")".Trim().Trim('"').Trim()
                $choice = $InstallDir
                # 'y' is a yes to the folder shown, not a folder named y.
                if ($answer -and $answer -notin 'y', 'yes') {
                    if ($answer -match '^~(?=$|[\\/])') { $answer = $env:USERPROFILE + $answer.Substring(1) }
                    # A bare name would land in the folder this window happens to be in, which is
                    # C:\Windows\System32 for a window opened as administrator.
                    if ($answer -notmatch '^([A-Za-z]:[\\/]|\\\\)') {
                        Write-Host ("'$answer' is not a full path. Type one that starts with a drive, like " +
                            "$env:USERPROFILE\$answer, or press Enter for the folder between the brackets.") `
                            -ForegroundColor Yellow
                        continue
                    }
                    $choice = [IO.Path]::GetFullPath($answer)
                }
                $problem = Get-FolderProblem $choice
                if ($problem) {
                    Write-Host "$problem Type the full path of another folder." -ForegroundColor Yellow
                    continue
                }
                $InstallDir = $choice
                break
            }
        }
    }

    if (Test-Path (Join-Path $InstallDir '.git')) {
        Write-Host "There is an installation in $InstallDir already; updating it."
        if ((Invoke-Git -C $InstallDir pull --ff-only) -ne 0) {
            Write-Host 'The update did not succeed; the installed version stays as it is.' -ForegroundColor Yellow
        }
    } else {
        Write-Host "Downloading MWops to $InstallDir"
        if ((Invoke-Git clone $RepoUrl $InstallDir) -ne 0) {
            throw "Downloading from $RepoUrl failed. Check the internet connection and run this installer again."
        }
    }

    $startScript = Join-Path $InstallDir 'launcher\start.ps1'
    if (-not (Test-Path $startScript) -or -not (Test-Path (Join-Path $InstallDir 'harness\harness.py'))) {
        throw "The download in $InstallDir is incomplete: the launcher or the harness is missing."
    }
    $ErrorActionPreference = 'Continue'
    & $python.Path (Join-Path $InstallDir 'harness\harness.py') --help *> $null
    $works = ($LASTEXITCODE -eq 0)
    $ErrorActionPreference = 'Stop'
    if (-not $works) { throw "MWops does not start with Python $($python.Version). Nothing else was changed." }
    Write-Host 'MWops is installed and starts.' -ForegroundColor Green

    # --- 3. Shortcuts -------------------------------------------------------------------------
    Step 'Shortcuts'
    $onDesktop = $Shortcuts -in 'both', 'desktop'
    $inStartMenu = $Shortcuts -in 'both', 'startmenu'
    if ($Shortcuts -eq 'ask') {
        $onDesktop = Confirm-Step 'Create a shortcut on the Desktop?'
        $inStartMenu = Confirm-Step 'Create a shortcut in the Start menu?'
    }
    if ($onDesktop) { Write-Host "Created $(New-Shortcut $DesktopDir $startScript $InstallDir)" }
    if ($inStartMenu) { Write-Host "Created $(New-Shortcut $StartMenuDir $startScript $InstallDir)" }
    if (-not $onDesktop -and -not $inStartMenu) {
        Write-Host 'No shortcuts. Start MWops with:'
        Write-Host "  powershell -ExecutionPolicy Bypass -File `"$startScript`""
    }

    # --- 4. Remote access ----------------------------------------------------------------------
    Step 'Remote access'
    $remoteMode = $Remote
    if ($Remote -eq 'ask') {
        $remoteMode = 'no'
        Write-Host 'MWops can also show its page on a phone or another device on your home network. That stays off unless you start'
        Write-Host 'MWops with a second shortcut, "MWops (remote)".'
        if (Confirm-Step 'Set up remote access?' $false) {
            $remoteMode = 'view'
            if (Confirm-Step 'May the other device also use the buttons (approve, start runs)? No: it can only watch.' $false) {
                $remoteMode = 'control'
            }
        }
    }
    if ($remoteMode -eq 'no') {
        Write-Host 'Not set up. Run this installer again to add it later.'
    } else {
        $remoteText = 'Start MWops with remote access: the page also opens on a phone or another device on your home network'
        if ($onDesktop) {
            Write-Host "Created $(New-Shortcut $DesktopDir $startScript $InstallDir 'MWops (remote)' "-Remote $remoteMode" $remoteText)"
        }
        if ($inStartMenu) {
            Write-Host "Created $(New-Shortcut $StartMenuDir $startScript $InstallDir 'MWops (remote)' "-Remote $remoteMode" $remoteText)"
        }
        if (-not $onDesktop -and -not $inStartMenu) {
            Write-Host 'Start MWops with remote access with:'
            Write-Host "  powershell -ExecutionPolicy Bypass -File `"$startScript`" -Remote $remoteMode"
        }

        $firewallScript = Join-Path $InstallDir 'launcher\firewall.ps1'
        if ($NoFirewall) {
            Write-Host 'Windows Firewall was left as it is (-NoFirewall).'
        } elseif (-not (Test-Path $firewallScript)) {
            Write-Host 'This version of MWops has no firewall script; Windows Firewall was left as it is.' `
                -ForegroundColor Yellow
        } else {
            Write-Host 'The other device gets through Windows Firewall with one rule: inbound TCP port 8765, to the Python that'
            Write-Host 'runs MWops, from devices on the local network only.'
            $allowPublic = $false
            $publicNets = @(Get-PublicNetworks)
            if ($publicNets.Count -gt 0) {
                Write-Host ("Windows marks the network this computer is on ($($publicNets -join ', ')) as Public: " +
                    'a network you do not trust.') -ForegroundColor Yellow
                Write-Host 'The rule normally covers networks marked Private only.' -ForegroundColor Yellow
                $allowPublic = Confirm-Step ('Is this your own home network, and may the rule cover networks marked ' +
                    'Public too?') $false
                if (-not $allowPublic) {
                    Write-Host 'The rule will cover Private networks. The other device gets through once this network is set to'
                    Write-Host 'Private in Windows Settings, Network & internet.'
                }
            }
            $ErrorActionPreference = 'Continue'
            & $firewallScript -Port 8765 -Public:$allowPublic      # it finds the Python the launcher starts
            $ruleMade = ($LASTEXITCODE -eq 0)
            $ErrorActionPreference = 'Stop'
            if (-not $ruleMade) {
                Write-Host 'Without the rule the other device may not get through. Create it later with:' -ForegroundColor Yellow
                Write-Host "  powershell -ExecutionPolicy Bypass -File `"$firewallScript`"" -ForegroundColor Yellow
            }
        }
    }

    # --- 5. Claude Code test ------------------------------------------------------------------
    if ($claude) {
        Step 'Claude Code test'
        Write-Host 'MWops runs its sessions through Claude Code. That needs a paid Claude plan or an API key, and'
        Write-Host 'signing in once in your browser.'
        $signedIn = Get-ClaudeSignIn $claude
        if ($signedIn -eq 'no') {
            Write-Host 'Claude Code is not signed in.' -ForegroundColor Yellow
            if (-not $NoPrompt -and (Confirm-Step 'Sign in now? Your browser opens for it.')) {
                $ErrorActionPreference = 'Continue'
                try { & $claude auth login | Out-Host } catch { }
                $ErrorActionPreference = 'Stop'
                $signedIn = Get-ClaudeSignIn $claude
            }
        }
        if ($signedIn -eq 'no') {
            Write-Host 'MWops will open, but no session can run until Claude Code is signed in. Sign in with:' `
                -ForegroundColor Yellow
            Write-Host '  claude auth login' -ForegroundColor Yellow
            Write-Host 'Run this installer again afterwards to test it.' -ForegroundColor Yellow
        } elseif ($NoClaudeTest) {
            if ($signedIn -eq 'yes') { Write-Host 'Claude Code is signed in.' }
            Write-Host 'The test question was skipped (-NoClaudeTest).'
        } else {
            if ($signedIn -eq 'yes') { Write-Host 'Claude Code is signed in.' }
            Write-Host 'Asking Claude one short test question, to see that a session really runs. This uses a very'
            Write-Host 'small part of your plan or credit...'
            $test = Test-ClaudeAnswer $claude
            if (-not $test.Problem) {
                Write-Host 'Claude answered: Claude Code works.' -ForegroundColor Green
                Show-PlanLimits $python.Path $InstallDir $test.Stream
            } else {
                Write-Host "Claude Code did not answer the test question: $($test.Problem)" -ForegroundColor Yellow
                Write-Host 'MWops will open, but its sessions will fail the same way. Check the sign-in, your plan or' `
                    -ForegroundColor Yellow
                Write-Host 'credit and the internet connection, and test again with:' -ForegroundColor Yellow
                Write-Host '  claude -p "Say ready"' -ForegroundColor Yellow
            }
        }
    }

    Step 'Done'
    Write-Host "MWops is in $InstallDir"
    Write-Host 'Every start checks for a new version, installs new dependencies and opens the page in your browser.'
    if (-not $NoStart -and (Confirm-Step 'Start MWops now?')) {
        Start-Process -FilePath (Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe') `
            -ArgumentList @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', "`"$startScript`"") `
            -WorkingDirectory $InstallDir
    }
}

try {
    Install-MWops
} catch {
    Write-Host ''
    Write-Host "The installation stopped: $($_.Exception.Message)" -ForegroundColor Red
}
