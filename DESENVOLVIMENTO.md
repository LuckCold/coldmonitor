# ColdMonitor — guia de desenvolvimento

Monitor de temperatura, uso, FPS e saúde do PC para Windows, com textos em português, inglês e espanhol.
O ColdMonitor é software livre, sob a licença [GNU GPL v3](LICENSE). Os repositórios do projeto são:

| Repositório | Para que serve |
|---|---|
| [`LuckCold/coldmonitor`](https://github.com/LuckCold/coldmonitor) | código-fonte, scripts de build e do instalador, e Releases (`ColdMonitor-Setup-x.y.z.exe`) |
| [`LuckCold/coldmonitor-dados`](https://github.com/LuckCold/coldmonitor-dados) | tabela de desempenho (`benchmarks.json`) e meta do Apoiar (`apoio.json`), baixadas pelo app |

---

## 1. Tecnologias usadas

### Linguagem e bibliotecas Python

| Item | Versão | Uso no ColdMonitor |
|---|---|---|
| **Python** | 3.13.5 (64 bits) | linguagem do app |
| **tkinter / ttk** | vem com o Python | janelas, abas, tema escuro, overlay e widget da barra de tarefas |
| **pythonnet** (`clr`) | 3.2.1 | carrega a LibreHardwareMonitorLib (.NET Framework) dentro do Python |
| **psutil** | 7.2.2 | uso de CPU e RAM, processos (detecção de jogo), discos |
| **pystray** | 0.19.5 | ícone na bandeja do sistema |
| **Pillow** (PIL) | 12.0.0 | desenha o ícone e o floco de neve animado (`floco.py`) |
| **qrcode** | 8.2 | QR Code do Pix na janela Apoiar (`apoio.py`) |
| **ctypes** | vem com o Python | chamadas Win32: janelas transparentes e "clique passa", atalhos globais (RegisterHotKey), mutex de instância única, posição do mouse |
| **sqlite3** | vem com o Python | histórico (`historico.db`): amostras, energia por dia, sessões de jogo, manutenções |
| **PyInstaller** | 6.22.3 | gera o `ColdMonitor.exe` (pasta única, sem precisar de Python instalado) |

As versões exatas estão em [`requirements.txt`](requirements.txt).

### Componentes de terceiros (binários, **não** ficam no git)

| Componente | Versão | Licença | Onde colocar | Para quê |
|---|---|---|---|---|
| [LibreHardwareMonitorLib](https://github.com/LibreHardwareMonitor/LibreHardwareMonitor/releases) | 0.9.6 | MPL 2.0 | `tools\LibreHardwareMonitor\` (todas as `.dll` do zip) | leitura dos sensores: temperaturas, clocks, watts, ventoinhas, SSDs |
| [PawnIO](https://github.com/namazso/PawnIO.Setup/releases) | atual | ver o repositório | `instalador\redist\PawnIO_setup.exe` | driver que a LHM usa para ler a temperatura da CPU; o instalador o instala se faltar |
| [PresentMon](https://github.com/GameTechDev/PresentMon/releases) (Intel) | 2.6.0 (console) | MIT | `tools\PresentMon\PresentMon.exe` + `LICENSE.txt` | FPS real, 1% low e o que limita o jogo (GPU, CPU ou trava de FPS) |
| `nvidia-smi` | vem com o driver NVIDIA | — | já no Windows | reserva para ler a GPU se a LHM falhar |

A lista de créditos que vai junto com o programa está em [`instalador/TERCEIROS.txt`](instalador/TERCEIROS.txt).

### Ferramentas de build e publicação

| Ferramenta | Versão | Uso |
|---|---|---|
| **Inno Setup 6** | 6.7.3 (`winget install JRSoftware.InnoSetup`) | gera o instalador em PT, EN e ES |
| **PowerShell** | 5.1 (do Windows) | scripts `build.ps1`, `gerar-instalador.ps1`, `publicar-tabela.ps1`, `instalador/tarefas.ps1` |
| **Git** + **GitHub CLI** (`gh`) | — | repositórios, Releases e publicação da tabela |
| Fonte **Segoe UI Symbol** (`seguisym.ttf`) | vem com o Windows | desenho do floco ❄ no ícone |

### Recursos do Windows usados

- **Tarefas agendadas** com "executar com privilégios mais altos" (`ColdMonitor` ao entrar no Windows e `ColdMonitor-Abrir` para o atalho): o app abre como administrador **sem** pedir UAC toda vez.
- **Mutex** `Local\ColdMonitor_Instancia` e evento `Local\ColdMonitor_Mostrar`: só uma cópia aberta; abrir de novo traz a janela para a frente.
- **Atalhos globais:** `Ctrl+Shift+F10` mostra/esconde o overlay; `Ctrl+Shift+F9` liga o modo de arrastar o overlay.
- **Dados do usuário:** `%LOCALAPPDATA%\ColdMonitor` (config, histórico, logs, tabela baixada).

---

## 2. Arquivos do projeto

| Arquivo | O que faz |
|---|---|
| `monitor_saude.py` | app principal: sensores (LHM), janela com abas (Saúde, Meu PC, Upgrades, Sensores, Jogos, Energia), barra de tarefas, bandeja, overlay, configurações |
| `analise.py` | histórico em SQLite, custo de energia, sessões de jogo, diagnóstico em texto, tendência e comparação antes/depois da manutenção |
| `pecas.py` | inventário de peças via PowerShell/CIM (CPU, GPU, placa-mãe, RAM, discos com saúde, monitores) |
| `upgrades.py` | descobre o gargalo (GPU, CPU, RAM, disco) e sugere peças com ganho estimado |
| `tabela.py` | carrega, valida e atualiza a tabela de desempenho (verifica o SHA-256) |
| `benchmarks.json` | tabela embutida (GPU: RTX 3060 = 100; CPU: Ryzen 7 5700X = 100) |
| `atualizacao.py` | verifica a versão mais recente no GitHub Releases (1x por dia), baixa o instalador, confere o SHA-256 e instala em silêncio (atualização em um clique) |
| `tela.py` | monitor ligado/apagado (aviso do Windows `GUID_CONSOLE_DISPLAY_STATE`) e tempo sem teclado/mouse, usados para separar a energia em jogos, uso normal e parado |
| `jogos.py` | identifica jogos sozinho: executável numa pasta de jogos (Steam, Epic, GOG, Xbox, EA, Ubisoft, Riot...) ou app em tela cheia por 1 min que não seja navegador/player; a lista manual fica só para o que não for identificado |
| `apoio.py` | botão **Apoiar** (o app é grátis): Pix com QR Code gerado no PC (BR Code estático do Banco Central, sem valor fixo), PayPal e Buy Me a Coffee. Forma de apoio sem dado preenchido não aparece |
| `rtss.py` | overlay dentro do jogo pelo RivaTuner (memória compartilhada `RTSSSharedMemoryV2`, sem injetar nada) quando o RTSS estiver aberto, e detecção de tela cheia exclusiva |
| `fps.py` | roda o PresentMon e calcula FPS, 1% low e o limitante |
| `floco.py` | floco de neve em 3 níveis (frio, pingando, derretendo) com animação |
| `idiomas.py` / `traducoes.py` | tradução (`t("texto em PT")`), números, moeda e datas por idioma |
| `build.ps1` | gera `icone.ico`/`icone.png` e roda o PyInstaller → `dist\ColdMonitor\` |
| `gerar-instalador.ps1` | roda o build e o Inno Setup → `instalador\saida\ColdMonitor-Setup-x.y.z.exe` |
| `instalador/ColdMonitor.iss` | script do Inno Setup (idiomas, PawnIO, tarefas, desinstala a versão antiga "Monitor de Saúde") |
| `instalador/tarefas.ps1` | cria/remove as tarefas agendadas e migra a instalação antiga |
| `publicar-tabela.ps1` | valida `benchmarks.json`, gera o `.sha256` e envia ao `coldmonitor-dados` |
| `Abrir Monitor.bat` | abre o app direto do código (`pythonw monitor_saude.py`) |

---

## 3. Como montar o ambiente do zero

```powershell
git clone https://github.com/LuckCold/coldmonitor.git ColdMonitor
cd ColdMonitor
python -m pip install -r requirements.txt
winget install JRSoftware.InnoSetup
```

Depois baixe os binários da tabela "Componentes de terceiros" e coloque nas pastas indicadas:

```
tools\LibreHardwareMonitor\*.dll
tools\PresentMon\PresentMon.exe
tools\PresentMon\LICENSE.txt
instalador\redist\PawnIO_setup.exe
```

Para publicar a tabela de desempenho com `publicar-tabela.ps1`, clone o repositório de dados dentro da pasta
(só quem tem acesso de escrita a ele precisa disso):

```powershell
git clone https://github.com/LuckCold/coldmonitor-dados.git publicacao
```

## 4. Rodar, compilar e publicar

Rodar pelo código (precisa de administrador para ler a temperatura da CPU):

```powershell
pythonw monitor_saude.py
```

Gerar o instalador:

```powershell
.\gerar-instalador.ps1
```

Lançar uma versão nova:

1. Mude `VERSAO` em `monitor_saude.py` e `#define Versao` em `instalador\ColdMonitor.iss`.
2. Rode `.\gerar-instalador.ps1`.
3. Gere o `.sha256` do instalador (`Get-FileHash`, minúsculas, formato `hash  nome.exe`).
4. Publique no repositório público **com os dois arquivos**. A tag precisa ser `vX.Y.Z` e os nomes
   `ColdMonitor-Setup-X.Y.Z.exe` e `ColdMonitor-Setup-X.Y.Z.exe.sha256`: sem eles o aviso de versão
   nova não aparece para os usuários (a partir da 1.2.0).

```powershell
gh release create v1.2.1 instalador\saida\ColdMonitor-Setup-1.2.1.exe instalador\saida\ColdMonitor-Setup-1.2.1.exe.sha256 --repo LuckCold/coldmonitor --title "ColdMonitor 1.2.1" --notes-file notas.md
```

As notas da versão aparecem no botão **Novidades** dentro do app.

Atualizar a tabela de desempenho para todos os usuários: edite `benchmarks.json`, mude `"versao"` para a data do dia (precisa ser maior que a anterior) e rode `.\publicar-tabela.ps1`.

---

## 5. Notas técnicas importantes

- **Caminho curto no Inno Setup:** o `gerar-instalador.ps1` compila numa pasta em `%TEMP%` porque caminhos longos passam do limite de 260 caracteres.
- **Ícone em cache:** o `build.ps1` usa `--clean`. Se o ícone não mudar, apague `build\ColdMonitor`.
- **Codificação:** `traducoes.py` e o `.iss` são UTF-8. No PowerShell 5.1, use `-Encoding utf8` e não grave com `Set-Content` sem isso (vira mojibake).
- **`benchmarks.json` com LF:** o repositório `coldmonitor-dados` usa `.gitattributes` `* -text` para o SHA-256 bater com o arquivo baixado.
- **FPS:** com o PresentMon, cada quadro é classificado como "GPU" se `MsGPUBusy` ≥ 85% do tempo do quadro, "CPU" se `MsCPUBusy` ≥ 85%, senão "trava" (limite de FPS / V-Sync).
- **Overlay:** janela `WS_EX_TRANSPARENT | LAYERED | TOOLWINDOW | NOACTIVATE`, então os cliques passam para o jogo, exceto no modo de arrastar.
  Essa janela não aparece em jogos com **tela cheia exclusiva**: nesse caso o app avisa uma vez por jogo e,
  se o RivaTuner Statistics Server estiver aberto, escreve o texto no OSD dele (o RTSS desenha dentro do jogo).
  O ColdMonitor nunca injeta código em jogos (risco de anti-cheat).
- **Atualização:** consulta `api.github.com/repos/LuckCold/coldmonitor/releases/latest` sem token
  (repositório público; limite de 60 consultas/hora por IP, o app faz 1 por dia). Só baixa arquivos de
  `github.com/LuckCold/coldmonitor/releases/download/`, recusa se o SHA-256 não bater e roda o
  instalador com `/VERYSILENT`; como o app já é administrador, não aparece UAC, e o instalador
  reabre o app (entrada `postinstall` sem `skipifsilent`). Nada é instalado sem o clique da pessoa.
- **Assinatura de código:** o instalador ainda não é assinado, por isso aparece o aviso do SmartScreen.

---

## Licença

Copyright © LuckCold. O ColdMonitor é software livre: você pode redistribuí-lo e/ou modificá-lo sob os termos
da [GNU General Public License versão 3](LICENSE), publicada pela Free Software Foundation.
Ele é distribuído na esperança de ser útil, mas **sem nenhuma garantia**. Veja a licença para os detalhes.
Os componentes de terceiros mantêm as próprias licenças (lista em [`instalador/TERCEIROS.txt`](instalador/TERCEIROS.txt)).
