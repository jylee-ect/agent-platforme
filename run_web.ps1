# Portal (React) dev server: http://localhost:5173/app/  (code changes show up immediately; API calls go to the backend on :8000)
$nodeDir = "C:\Program Files\nodejs"
if ((Test-Path $nodeDir) -and ($env:Path -notlike "*$nodeDir*")) { $env:Path = "$nodeDir;$env:Path" }
Set-Location "$PSScriptRoot\web"
if (-not (Test-Path node_modules)) { npm ci }
npm run dev
