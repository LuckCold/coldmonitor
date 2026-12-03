# Publica uma nova versao da tabela de desempenho para todos os ColdMonitors.
#
# 1) Edite benchmarks.json e mude "versao" para a data de hoje (ex.: 2027-01-15).
#    A versao precisa ser MAIOR que a anterior, senao os programas ignoram o arquivo.
# 2) Rode este script. Ele valida o arquivo, gera o .sha256 e envia os dois para
#    github.com/LuckCold/coldmonitor-dados (pasta "publicacao" = copia local do repositorio).
# Os ColdMonitors instalados verificam uma vez por semana.
param([switch]$SemEnviar)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
python -c "import json, tabela; d = tabela.validar(json.load(open('benchmarks.json', encoding='utf-8'))); print('OK: versao', d['versao'], '-', len(d['gpus']), 'GPUs,', len(d['cpus']), 'CPUs')"
if ($LASTEXITCODE) { throw "benchmarks.json invalido" }
$hash = (Get-FileHash benchmarks.json -Algorithm SHA256).Hash.ToLower()
[IO.File]::WriteAllText("$PSScriptRoot\benchmarks.json.sha256", "$hash  benchmarks.json`n")
"Gerado benchmarks.json.sha256 ($hash)"
if ($SemEnviar) { return }

Copy-Item benchmarks.json, benchmarks.json.sha256 publicacao -Force
Set-Location publicacao
$versao = python -c "import json; print(json.load(open('benchmarks.json', encoding='utf-8'))['versao'])"
git add benchmarks.json benchmarks.json.sha256
git diff --cached --quiet
if ($LASTEXITCODE -eq 0) { "Nada mudou: nada para enviar."; return }
git commit -m "Tabela de desempenho $versao"
git push
"Publicado: https://raw.githubusercontent.com/LuckCold/coldmonitor-dados/main/benchmarks.json"
