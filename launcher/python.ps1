<#
Which Python MWops runs with. launch.ps1 and firewall.ps1 read this file (dot-sourced), so both
answer that question the same way. install.ps1 carries its own copy of Get-PythonInfo and
Find-Python, because it runs before this folder exists.
#>
$MinPython = [version]'3.14'      # the oldest Python the harness has been run on; keep equal to install.ps1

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

function Get-Requirements($root) {
    # The packages requirements.txt asks for. None: MWops runs on the Python found, without .venv.
    $file = Join-Path $root 'requirements.txt'
    if (-not (Test-Path $file)) { return @() }
    return @(Get-Content $file | Where-Object { $_.Trim() -and -not $_.Trim().StartsWith('#') })
}

function Get-ServerProgram($exe) {
    # The program that ends up listening on the port, which is the one Windows Firewall sees.
    # python.exe in a .venv only starts the Python the environment was made from.
    $ErrorActionPreference = 'Continue'
    try {
        $out = & $exe -c "import sys; print(getattr(sys, '_base_executable', '') or sys.executable)" 2>$null
        if ($LASTEXITCODE -eq 0 -and "$out".Trim()) { return "$out".Trim() }
    } catch { }
    return "$exe"
}
