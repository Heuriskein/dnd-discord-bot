# Stops and removes the "gmbot" service. Your .env and scheduled messages (data\) are kept.
$wrapper = Join-Path $PSScriptRoot 'gmbot-service.exe'
$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $admin) {
    Start-Process powershell.exe -Verb RunAs -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`""
    exit
}
& $wrapper stop
& $wrapper uninstall
Read-Host 'Press Enter to close'
