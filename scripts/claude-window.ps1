# Start Claude Code for this project in its own Windows Terminal window.
#
#   powershell -ExecutionPolicy Bypass -File scripts\claude-window.ps1
#
# Uses the project folder (so .mcp.json and the /find-issues command load) and clears
# CLAUDE* variables first, so a window started from inside another Claude session doesn't
# inherit that session and run as its child (no saved transcript, etc.).
param([switch]$Inside)

$project = Split-Path -Parent $PSScriptRoot

if (-not $Inside) {
    # Re-launch this script inside a new Windows Terminal window, then exit.
    # No ";" anywhere in these arguments: wt.exe treats ";" as "open another tab".
    wt.exe -w new --title "FirstPR - Claude Code" -d "$project" `
        powershell -NoExit -ExecutionPolicy Bypass -File "$PSCommandPath" -Inside
    exit
}

Get-ChildItem env: | Where-Object { $_.Name -like "CLAUDE*" } | ForEach-Object {
    Remove-Item "env:$($_.Name)"
}
# Pick up PATH changes made after this terminal's parent started (e.g. a fresh install).
$env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" +
            [Environment]::GetEnvironmentVariable("Path", "User")
$bin = Join-Path $env:USERPROFILE ".local\bin"
if (($env:Path -split ";") -notcontains $bin) { $env:Path += ";$bin" }

Set-Location $project
claude
