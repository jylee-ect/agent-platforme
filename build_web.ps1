# Build the portal (React) into web\dist. The backend serves it at http://127.0.0.1:8000/app/ after a restart.
$nodeDir = "C:\Program Files\nodejs"
if ((Test-Path $nodeDir) -and ($env:Path -notlike "*$nodeDir*")) { $env:Path = "$nodeDir;$env:Path" }
Set-Location "$PSScriptRoot\web"
npm ci
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
npm run build
