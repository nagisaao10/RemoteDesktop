# RemoteDesk-v3 launcher
# Starts server.py --plain and the Cloudflare Tunnel in separate windows.

$serverDir = "D:\Programming\RemoteDesktop\RemoteDesk-v3"

# 1. Server in a new window
Start-Process powershell -ArgumentList @(
    "-NoExit",
    "-Command",
    "cd `"$serverDir`"; py server.py --plain"
)

# Give the server a moment to start listening
Start-Sleep -Seconds 2

# 2. Tunnel in a new window
Start-Process powershell -ArgumentList @(
    "-NoExit",
    "-Command",
    "cd `"$env:USERPROFILE`"; cloudflared tunnel run remotedesk"
)

Write-Host "Started. To stop, press Ctrl+C in each window."