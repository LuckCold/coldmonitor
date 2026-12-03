<p align="center"><img src="imagens/icone.png" width="96" alt="ColdMonitor"></p>

<h1 align="center">ColdMonitor</h1>

<p align="center">
Temperatura, FPS e saúde do seu PC — explicados em português. Grátis, sem anúncios e de código aberto.<br>
<b><a href="https://github.com/LuckCold/coldmonitor/releases/latest">⬇ Baixar a versão mais recente</a></b>
</p>

---

## O que ele faz

- **Temperaturas e uso** de CPU, GPU, RAM e discos, direto na barra de tarefas.
- **Floco de neve que derrete:** fica nítido com tudo frio, pinga quando algo chega perto do limite e derrete quando passa.
- **FPS real nos jogos** (PresentMon), com overlay por cima do jogo: compacto, recolhível e arrastável.
- **Diagnóstico em português:** "sua CPU está quente para a carga que tem → limpe o cooler / troque a pasta térmica".
- **Próximos upgrades:** descobre o que limita os seus jogos (GPU, CPU, RAM, disco) e sugere peças com ganho estimado.
- **Custo de energia em R$** por dia, mês e por jogo.
- **Antes e depois da manutenção:** compara as temperaturas com a mesma carga.
- **Meu PC:** todas as peças, saúde dos discos e um resumo para colar no Discord ou em anúncios.
- **Atualização em um clique:** avisa quando sai versão nova e atualiza sem precisar baixar nada.
- Português, inglês e espanhol.

<p align="center">
<img src="imagens/barra.png" alt="Barra de tarefas"><br>
<img src="imagens/floco.png" width="420" alt="Floco de neve: frio, pingando, derretendo"><br>
<img src="imagens/upgrades.png" width="760" alt="Aba Upgrades">
</p>

## Instalação

1. Baixe o `ColdMonitor-Setup-x.y.z.exe` na página de [versões](https://github.com/LuckCold/coldmonitor/releases/latest).
2. Execute e siga o instalador (escolha o idioma).
3. Pronto: o ColdMonitor abre com o Windows e mostra as temperaturas na barra de tarefas.

### "O Windows protegeu o computador"?

O ColdMonitor ainda não tem assinatura digital paga, então o SmartScreen avisa por ser um programa novo.
Clique em **Mais informações → Executar assim mesmo**.
Para conferir que o arquivo é o original, compare o SHA-256 publicado em cada versão:

```powershell
Get-FileHash .\ColdMonitor-Setup-1.0.0.exe -Algorithm SHA256
```

## Requisitos

- Windows 10 ou 11 (64 bits).
- Permissão de administrador na instalação: a leitura de temperatura da CPU usa o driver
  [PawnIO](https://github.com/namazso/PawnIO.Setup), instalado automaticamente se faltar.
- Testado com AMD Ryzen + NVIDIA. GPUs AMD e Intel são lidas, mas foram menos testadas.

## Privacidade

Tudo fica no seu PC (`%LOCALAPPDATA%\ColdMonitor`). O ColdMonitor só se conecta à internet para:

- consultar uma vez por semana a [tabela de desempenho](https://github.com/LuckCold/coldmonitor-dados);
- verificar uma vez por dia se há versão nova nesta página (dá para desligar em Configurações);
- ao abrir a janela **Apoiar**, ler a meta atual (no máximo a cada 6 horas), do mesmo repositório da tabela.

Nenhuma dessas consultas envia dados seus. A atualização só é instalada quando você clica em
**Atualizar agora**, e o arquivo baixado é conferido pelo SHA-256 antes de instalar.

**Doações:** o QR Code do Pix é gerado no próprio PC, e PayPal e Buy Me a Coffee abrem no navegador.
O ColdMonitor não recebe nem guarda nenhum dado de quem doa.

## Código aberto

O ColdMonitor é software livre, sob a licença [GNU GPL v3](LICENSE): você pode ler, compilar, modificar
e redistribuir o código, desde que as versões modificadas continuem abertas sob a mesma licença.
Como montar o ambiente e gerar o instalador: [DESENVOLVIMENTO.md](DESENVOLVIMENTO.md).

## Componentes de terceiros

[LibreHardwareMonitorLib](https://github.com/LibreHardwareMonitor/LibreHardwareMonitor) (MPL 2.0),
[PawnIO](https://github.com/namazso/PawnIO.Setup),
[PresentMon](https://github.com/GameTechDev/PresentMon) (Intel, MIT),
pythonnet (MIT), psutil (BSD), Pillow (HPND), pystray (LGPL v3), qrcode (BSD), Python (PSF).
A lista acompanha o programa em `TERCEIROS.txt`.

---

<details>
<summary><b>English</b></summary>

**ColdMonitor** shows CPU/GPU temperatures and usage on the taskbar, real in-game FPS with an overlay,
plain-language health diagnosis, upgrade suggestions based on what actually limits your games,
energy cost and a parts inventory. Available in English, Portuguese and Spanish.

[Download the latest version](https://github.com/LuckCold/coldmonitor/releases/latest) ·
Windows 10/11 64-bit · If SmartScreen warns, click **More info → Run anyway**.

ColdMonitor is free and open source software, licensed under the [GNU GPL v3](LICENSE).
Donations are handled by Pix, PayPal or Buy Me a Coffee; the app never receives or stores donor data.
</details>

Copyright © LuckCold. Licenciado sob a [GNU GPL v3](LICENSE).
