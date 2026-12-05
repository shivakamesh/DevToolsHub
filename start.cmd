@echo off
rem Starts the site locally and opens the AI Agent Builder in your browser once the server is ready.
rem Stop the server with Ctrl+C.
cd /d "%~dp0"
set "URL=http://localhost:5050/ai-agent-builder"
start "" /min powershell -NoProfile -ExecutionPolicy Bypass -Command "for ($i = 0; $i -lt 300; $i++) { try { Invoke-WebRequest '%URL%' -UseBasicParsing -TimeoutSec 2 | Out-Null; Start-Process '%URL%'; break } catch { Start-Sleep -Seconds 1 } }"
dotnet run --launch-profile http
