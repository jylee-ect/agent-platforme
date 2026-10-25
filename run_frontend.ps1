param(
    [string]$BindHost = "0.0.0.0",
    [int]$Port = 8501
)
Set-Location "$PSScriptRoot\frontend"
& "$PSScriptRoot\.venv\Scripts\python.exe" -m streamlit run app.py `
    --server.address $BindHost --server.port $Port `
    --server.headless true --browser.gatherUsageStats false
