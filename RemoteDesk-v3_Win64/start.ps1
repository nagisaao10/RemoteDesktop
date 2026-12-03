# RemoteDesk-v3 launcher (relay mode)
# Starts server.py --plain and agent.py in separate windows.
# To stop, press Ctrl+C in each window.

$serverDir = Split-Path -Parent $MyInvocation.MyCommand.Path

# 1. Server in a new window (plain HTTP on 127.0.0.1 only; the relay is the entrance)
Start-Process powershell -ArgumentList @(
    "-NoExit",
    "-Command",
    "cd `"$serverDir`"; py server.py --plain"
)

# Give the server a moment to start listening
Start-Sleep -Seconds 2

# 2. Relay agent in a new window
Start-Process powershell -ArgumentList @(
    "-NoExit",
    "-Command",
    "cd `"$serverDir`"; py agent.py"
)

Write-Host "Started. To stop, press Ctrl+C in each window."