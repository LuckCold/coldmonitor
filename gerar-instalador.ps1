# Gera instalador\saida\ColdMonitor-Setup-<versao>.exe
# 1) compila o programa (build.ps1)  2) empacota com o Inno Setup.
# Compila numa pasta temporaria curta: caminhos longos passam do limite de 260 caracteres.
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

powershell -NoProfile -ExecutionPolicy Bypass -File .\build.ps1
if ($LASTEXITCODE) { throw "build.ps1 falhou" }

$iscc = @("$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe", "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe") |
    Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { throw "Inno Setup 6 nao encontrado (winget install JRSoftware.InnoSetup)" }

$tmp = Join-Path $env:TEMP "MSBuild_$(Get-Random)"
New-Item -ItemType Directory -Force "$tmp\instalador" | Out-Null
Copy-Item dist "$tmp\dist" -Recurse
Copy-Item icone.ico $tmp
Copy-Item instalador\ColdMonitor.iss, instalador\tarefas.ps1, instalador\TERCEIROS.txt "$tmp\instalador"
Copy-Item LICENSE "$tmp\instalador\LICENSE.txt"
Copy-Item instalador\redist "$tmp\instalador\redist" -Recurse
try {
    & $iscc /Q "$tmp\instalador\ColdMonitor.iss"
    if ($LASTEXITCODE) { throw "ISCC falhou ($LASTEXITCODE)" }
    New-Item -ItemType Directory -Force instalador\saida | Out-Null
    Copy-Item "$tmp\instalador\saida\*.exe" instalador\saida -Force
    Get-ChildItem instalador\saida\*.exe | ForEach-Object { "Gerado: $($_.FullName) ($([math]::Round($_.Length/1MB,1)) MB)" }
} finally {
    Remove-Item $tmp -Recurse -Force -ErrorAction SilentlyContinue
}

