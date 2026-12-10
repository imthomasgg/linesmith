# Starts dashboard.py hidden, with ODDS_API_KEY loaded from the user environment.
# Output goes to logs\dashboard.log / logs\dashboard_err.log.
$d = Split-Path -Parent $MyInvocation.MyCommand.Path
# Kalshi large-order paper tracker (tennis-longshots\kalshi_tracker.py): start hidden unless one is already running
$kt = 'C:\Users\thoma\OneDrive\Documents\Model\tennis-longshots'
$ktRunning = Get-CimInstance Win32_Process -Filter "Name='python.exe'" -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandLine -like '*kalshi_tracker.py*' }
if (-not $ktRunning -and (Test-Path "$kt\kalshi_tracker.py")) {
    Start-Process -FilePath 'C:\Users\thoma\AppData\Local\Python\pythoncore-3.14-64\python.exe' `
        -ArgumentList '-u', 'kalshi_tracker.py' -WorkingDirectory $kt -WindowStyle Hidden `
        -RedirectStandardOutput "$kt\tracking\kalshi_tracker.stdout" -RedirectStandardError "$kt\tracking\kalshi_tracker.stderr"
}
# Already running? (port 8050 listening) -> don't start a second copy
if (Get-NetTCPConnection -LocalPort 8050 -State Listen -ErrorAction SilentlyContinue) { exit 0 }
$env:ODDS_API_KEY = [Environment]::GetEnvironmentVariable('ODDS_API_KEY', 'User')
$env:PYTHONUNBUFFERED = '1'
New-Item -ItemType Directory -Force "$d\logs" | Out-Null
Set-Location $d
& "$d\.venv\Scripts\python.exe" "$d\dashboard.py" >> "$d\logs\dashboard.log" 2>> "$d\logs\dashboard_err.log"
