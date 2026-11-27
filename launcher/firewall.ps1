<#
MWops remote access: the Windows Firewall rule that lets a device on your home network reach the
page while MWops runs with remote access (the "MWops (remote)" shortcut, or start.ps1 -Remote).

    firewall.ps1 [-Port 8765]            create or repair the rule, for networks marked Private
    firewall.ps1 [-Port 8765] -Public    also for networks Windows marks as Public
    firewall.ps1 [-Port 8765] -Remove    remove the rule again
    firewall.ps1 [-Port 8765] -Check     only look: say what is wrong and how to repair it

The rule allows inbound TCP on that one port, to the Python that runs MWops, from devices on the
same local network only. It names the program, so it stops matching when Python moves to another
folder (a new version, for example); -Check sees that, and running this script again repairs it.
-Program names the Python yourself; without it the script takes the one the launcher starts.

Changing the firewall needs administrator rights: Windows asks for them once, for this script
only. -Check never asks and never changes anything.

Exit code 0: the rule is as asked (-Check: nothing is wrong). 1: it is not.
#>
param(
    [int]$Port = 8765,
    [string]$Program = '',
    [switch]$Public,
    [switch]$Remove,
    [switch]$Check,
    [switch]$Elevated      # set by this script itself, for its second run with administrator rights
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$Root = Split-Path -Parent $PSScriptRoot
$Name = "MWops remote access (TCP $Port)"
$Profiles = @('Private')
if ($Public) { $Profiles += 'Public' }

function Get-Rule {
    @(Get-NetFirewallRule -DisplayName $Name -ErrorAction SilentlyContinue)
}

function Get-RuleProgram($rule) {
    # The program a rule is for; 'Any' when it names none.
    try { return "$(($rule | Get-NetFirewallApplicationFilter).Program)" } catch { return '' }
}

function Test-SamePath($one, $other) {
    if (-not $one -or -not $other) { return $false }
    try {
        $one = [IO.Path]::GetFullPath([Environment]::ExpandEnvironmentVariables($one))
        $other = [IO.Path]::GetFullPath([Environment]::ExpandEnvironmentVariables($other))
    } catch { }
    return ($one.TrimEnd('\') -ieq $other.TrimEnd('\'))
}

function Get-DefaultProgram {
    # The Python the launcher starts the server with: the one behind .venv when requirements.txt
    # asks for packages, otherwise the newest Python that is new enough.
    . (Join-Path $PSScriptRoot 'python.ps1')
    $venvPython = Join-Path $Root '.venv\Scripts\python.exe'
    if (@(Get-Requirements $Root).Count -gt 0 -and (Test-Path $venvPython)) {
        return (Get-ServerProgram $venvPython)
    }
    $python = Find-Python
    if ($python) { return (Get-ServerProgram $python.Path) }
    return ''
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

function Test-Done {
    # Is the firewall already as asked?
    $rules = @(Get-Rule)
    if ($Remove) { return ($rules.Count -eq 0) }
    if ($rules.Count -ne 1) { return $false }
    $rule = $rules[0]
    $covers = "$($rule.Profile)"
    return ("$($rule.Enabled)" -eq 'True' -and "$($rule.Action)" -eq 'Allow' -and
        "$($rule.Direction)" -eq 'Inbound' -and $covers -match 'Private' -and
        (($covers -match 'Public') -eq [bool]$Public) -and
        (Test-SamePath (Get-RuleProgram $rule) $Program))
}

function Set-Rule {
    Get-Rule | Remove-NetFirewallRule
    if (-not $Remove) {
        New-NetFirewallRule -DisplayName $Name -Group 'MWops' `
            -Description 'Lets a device on the local network open the MWops page while MWops runs with remote access.' `
            -Direction Inbound -Action Allow -Protocol TCP -LocalPort $Port -Program $Program `
            -RemoteAddress LocalSubnet -Profile $Profiles | Out-Null
    }
}

function Show-Problem($lines) {
    foreach ($line in $lines) { Write-Host "  $line" -ForegroundColor Yellow }
}

if (-not $Program -and -not $Remove) { $Program = Get-DefaultProgram }

# --- Only look ---------------------------------------------------------------------------------
if ($Check) {
    $problems = 0
    $fix = "powershell -ExecutionPolicy Bypass -File `"$PSCommandPath`""
    if ($Port -ne 8765) { $fix += " -Port $Port" }
    $asks = '(Windows asks for administrator rights)'
    $rules = @(Get-Rule)
    if ($rules.Count -eq 0) {
        $problems++
        Show-Problem @(
            "Windows Firewall has no MWops rule for port $Port, so the other device may not get through.",
            "Create the rule with $asks`:", "  $fix")
    } else {
        $rule = $rules[0]
        $covers = "$($rule.Profile)"
        $keep = ''
        if ($covers -match 'Public|Any') { $keep = ' -Public' }
        $ruleProgram = Get-RuleProgram $rule
        if ("$($rule.Enabled)" -ne 'True' -or "$($rule.Action)" -ne 'Allow' -or "$($rule.Direction)" -ne 'Inbound') {
            $problems++
            Show-Problem @(
                "The MWops firewall rule for port $Port is switched off or was changed, so the other device may not get through.",
                "Repair it with $asks`:", "  $fix$keep")
        } elseif ($Program -and -not (Test-SamePath $ruleProgram $Program)) {
            $problems++
            if (-not $ruleProgram -or $ruleProgram -eq 'Any') {
                $what = 'is not tied to the Python that runs MWops'
            } elseif (-not (Test-Path $ruleProgram)) {
                $what = "is for a Python that is gone ($ruleProgram)"
            } else {
                $what = "is for another Python ($ruleProgram)"
            }
            Show-Problem @(
                "The MWops firewall rule for port $Port $what.",
                "MWops now runs with $Program, so the other device may not get through.",
                "Repair the rule with $asks`:", "  $fix$keep")
        }
        $publicNets = @(Get-PublicNetworks)
        if ($publicNets.Count -gt 0 -and $covers -notmatch 'Public|Any') {
            $problems++
            Show-Problem @(
                "Windows marks this network ($($publicNets -join ', ')) as Public, and the MWops firewall rule covers",
                'Private networks only, so the other device will not get through. If this is your own home network:',
                "set it to Private in Windows Settings, Network & internet, or widen the rule with $asks`:",
                "  $fix -Public")
        }
    }
    if ($Program) {
        # A rule that blocks this Python wins from every rule that allows. Windows makes one when
        # its question "allow Python on this network?" is answered with Cancel.
        $blocked = @()
        try {
            $blocked = @(Get-NetFirewallApplicationFilter -Program $Program -ErrorAction SilentlyContinue |
                Get-NetFirewallRule -ErrorAction SilentlyContinue |
                Where-Object { "$($_.Enabled)" -eq 'True' -and "$($_.Action)" -eq 'Block' -and
                    "$($_.Direction)" -eq 'Inbound' })
        } catch { }
        if ($blocked.Count -gt 0) {
            $problems++
            Show-Problem @(
                'Windows Firewall has a rule that blocks this Python, and a blocking rule wins. Remove it under',
                'Windows Security, Firewall & network protection, Allow an app through firewall:',
                "  $Program")
        }
    }
    if ($problems -gt 0) { exit 1 }
    Write-Host "  Windows Firewall: the MWops rule for port $Port is in place."
    exit 0
}

# --- Create, repair or remove ------------------------------------------------------------------
if (-not $Remove -and (-not $Program -or -not (Test-Path $Program))) {
    if (-not $Elevated) {
        Write-Host ('The Python that runs MWops was not found, so the rule cannot be tied to it. Run the MWops ' +
            'installer again, or name it with -Program.') -ForegroundColor Red
    }
    exit 1
}

if ($Elevated) {
    # The second run, in a hidden window: only do the work. The first run checks and reports.
    try { Set-Rule; exit 0 } catch { exit 1 }
}

if (Test-Done) {
    if ($Remove) { Write-Host "There is no MWops firewall rule for port $Port." }
    else { Write-Host "The firewall rule for port $Port is there already ($($Profiles -join ' and ') networks)." }
    exit 0
}

$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$isAdmin = ([Security.Principal.WindowsPrincipal]$identity).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)
if ($isAdmin) {
    try {
        Set-Rule
    } catch {
        Write-Host "Windows Firewall refused the change: $($_.Exception.Message)" -ForegroundColor Red
        exit 1
    }
} else {
    Write-Host 'Windows now asks for administrator rights, to change the firewall.'
    # The program goes along by name: the administrator may be another account, with another Python.
    $arguments = "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`" -Port $Port -Elevated"
    if ($Program) { $arguments += " -Program `"$Program`"" }
    if ($Public) { $arguments += ' -Public' }
    if ($Remove) { $arguments += ' -Remove' }
    try {
        Start-Process -FilePath (Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe') `
            -ArgumentList $arguments -Verb RunAs -WindowStyle Hidden -Wait
    } catch {
        Write-Host 'The firewall was not changed: the request for administrator rights was declined.' `
            -ForegroundColor Yellow
        exit 1
    }
}

if (-not (Test-Done)) {
    Write-Host 'The firewall was not changed.' -ForegroundColor Yellow
    exit 1
}
if ($Remove) {
    Write-Host "Removed the firewall rule for port $Port." -ForegroundColor Green
} else {
    Write-Host ("Created the firewall rule `"$Name`": inbound TCP port $Port to $Program, from the local " +
        "network, on $($Profiles -join ' and ') networks.") -ForegroundColor Green
}
exit 0
