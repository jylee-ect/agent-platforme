param(
    [string]$BindHost = "0.0.0.0",
    [int]$Port = 8000
)
Set-Location "$PSScriptRoot\backend"
& "$PSScriptRoot\.venv\Scripts\python.exe" -m uvicorn app.main:app --host $BindHost --port $Port --reload
