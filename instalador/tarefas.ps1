# Chamado pelo instalador (ja elevado). Cria as tarefas que abrem o ColdMonitor como
# administrador sem pedir UAC, e limpa restos de versoes antigas ("Monitor de Saude").
param(
    [Parameter(Mandatory)][string]$Exe,
    [string]$Usuario = "$env:USERDOMAIN\$env:USERNAME",
    [switch]$Remover
)
$ErrorActionPreference = "Continue"
$tarefa = "ColdMonitor"

# Fecha qualquer copia em execucao (versao atual ou antiga)
Get-Process ColdMonitor, MonitorSaude -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
Start-Sleep -Milliseconds 800

# Tarefas do nome antigo nunca devem sobrar
foreach ($t in "MonitorSaude", "MonitorSaude-Abrir") {
    Unregister-ScheduledTask -TaskName $t -Confirm:$false -ErrorAction SilentlyContinue
}

if ($Remover) {
    Unregister-ScheduledTask -TaskName $tarefa -Confirm:$false -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName "$tarefa-Abrir" -Confirm:$false -ErrorAction SilentlyContinue
    exit 0
}

# Versao bem antiga guardava tudo em %LOCALAPPDATA%\Programs\MonitorSaude
$antiga = Join-Path $env:LOCALAPPDATA "Programs\MonitorSaude"
$dados = Join-Path $env:LOCALAPPDATA "ColdMonitor"
if (Test-Path "$antiga\MonitorSaude.exe") {
    New-Item -ItemType Directory -Force $dados | Out-Null
    if (-not (Test-Path "$dados\monitor_config.json") -and -not (Test-Path "$env:LOCALAPPDATA\MonitorSaude\monitor_config.json")) {
        foreach ($f in "monitor_config.json", "historico.db") {
            if (Test-Path "$antiga\$f") { Copy-Item "$antiga\$f" $dados -Force }
        }
        if (Test-Path "$antiga\logs") { Copy-Item "$antiga\logs" $dados -Recurse -Force }
    }
    Remove-Item $antiga -Recurse -Force -ErrorAction SilentlyContinue
    Remove-Item (Join-Path ([Environment]::GetFolderPath("Programs")) "Monitor de Saude.lnk") -Force -ErrorAction SilentlyContinue
}

$pasta = Split-Path $Exe
$principal = New-ScheduledTaskPrincipal -UserId $Usuario -LogonType Interactive -RunLevel Highest
$config = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew
# Ao fazer login: inicia escondido, so com o texto na barra
Register-ScheduledTask -TaskName $tarefa -Principal $principal -Settings $config -Force `
    -Action (New-ScheduledTaskAction -Execute $Exe -Argument "--minimizado" -WorkingDirectory $pasta) `
    -Trigger (New-ScheduledTaskTrigger -AtLogOn -User $Usuario) `
    -Description "ColdMonitor" | Out-Null
# Usada pelos atalhos: abre a janela (se ja estiver rodando, mostra a existente)
$config.MultipleInstances = "Parallel"
Register-ScheduledTask -TaskName "$tarefa-Abrir" -Principal $principal -Settings $config -Force `
    -Action (New-ScheduledTaskAction -Execute $Exe -WorkingDirectory $pasta) `
    -Description "ColdMonitor (abrir janela)" | Out-Null
