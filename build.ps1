# Gera dist\ColdMonitor\ColdMonitor.exe (pasta unica, sem precisar de Python instalado)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

# Icone do ColdMonitor (estilo Gelo): floco com pontas sobre quadrado arredondado azul
python gerar_icone.py

# Somente as DLLs necessarias da LibreHardwareMonitorLib (sem o app grafico dela)
$dados = Get-ChildItem tools\LibreHardwareMonitor\*.dll | ForEach-Object { "--add-binary=$($_.FullName);lhm" }

python -m PyInstaller monitor_saude.py --name ColdMonitor --onedir --noconsole --noconfirm --clean `
    --uac-admin --icon icone.ico --add-data "icone.ico;." --add-data "icone.png;." --add-data "benchmarks.json;." `
    --add-binary "tools\PresentMon\PresentMon.exe;presentmon" --add-data "tools\PresentMon\LICENSE.txt;presentmon" `
    --collect-all clr_loader --hidden-import clr @dados
