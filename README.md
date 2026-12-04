<p align="center"><img src="imagens/icone.png" width="96" alt="ColdMonitor"></p>

<h1 align="center">ColdMonitor</h1>

<p align="center">
Temperatura, FPS e saúde do seu PC, explicados em português.<br>
Grátis, sem anúncios e de código aberto.<br><br>
<b><a href="https://github.com/LuckCold/coldmonitor/releases/latest">⬇ Baixar a versão mais recente</a></b>
&nbsp;·&nbsp;
<a href="#-apoie-o-coldmonitor">♥ Apoiar</a>
</p>

<p align="center">
<img src="imagens/janela-escuro.png" width="800" alt="Janela principal do ColdMonitor no tema Gelo">
</p>

---

## O que ele faz

**Saúde do PC, sem jargão**
- **Temperaturas e uso** de CPU, GPU, RAM e discos, direto na barra de tarefas ou em ícones perto do relógio.
- **Resumo em uma linha:** "Tudo frio" com o floco de neve. Quando algo precisa de atenção, o floco fica âmbar ou vermelho e derrete.
- **Diagnóstico em português:** "sua CPU está quente para a carga que tem → limpe o cooler / troque a pasta térmica".
- **Antes e depois da manutenção:** compara as temperaturas com a mesma carga e mostra quantos °C você ganhou.

**Jogos**
- **FPS real** (PresentMon), 1% low e frametime, num overlay por cima do jogo: compacto, recolhível e arrastável.
- **O que limita o jogo:** CPU, GPU ou limite de FPS, além de modelo, driver, hot spot e núcleo mais usado.
- **Tela cheia exclusiva:** com o RivaTuner (RTSS) aberto, o overlay aparece dentro do jogo. Nada é injetado no jogo.
- **Jogos reconhecidos sozinhos:** Steam, Epic, GOG, Xbox, EA, Ubisoft, Riot, Rockstar e Battle.net, sem cadastrar nada.

**Upgrades, peças e energia**
- **Próximos upgrades:** descobre o que limita os seus jogos (GPU, CPU, RAM, disco) e sugere peças com ganho estimado.
- **Meu PC:** todas as peças, saúde dos discos e um resumo para colar no Discord ou em anúncios.
- **Custo de energia em R$** por dia, mês e jogo, separado em jogos, uso normal e PC parado, com gráfico dos últimos 30 dias.

**Testes de estabilidade** (aba Testes)
- **Processador, memória RAM e placa de vídeo:** cada teste põe a peça em carga máxima e confere cada resultado, como o OCCT. Mostra se o PC aguenta overclock, undervolt, XMP/EXPO ou um cooler novo sem errar nem travar.
- **Teste de jogo:** processador, placa de vídeo e RAM ao mesmo tempo, alternando menu, carregamento, jogo e picos de carga. Pega o que os testes separados não pegam: a fonte no consumo máximo e o calor dentro do gabinete, com FPS médio e 1% low.
- **Placa de vídeo com DirectX 11** e OpenGL de reserva, os dois já vêm no Windows. Nada para instalar.
- **Durações de 10, 30 ou 60 minutos**, com gráfico ao vivo de temperatura, frequência e consumo.
- **Segurança:** para sozinho se a CPU passar de 95 °C ou a GPU de 90 °C, ou se a temperatura deixar de ser lida. Cada teste grava um log, e se o PC desligar no meio, o ColdMonitor avisa na próxima vez que abrir.

> ⚠ **Os testes levam as peças ao limite de propósito.** Uma peça instável ou uma fonte fraca pode fazer o PC travar, reiniciar, dar tela azul ou desligar, e o que não estiver salvo se perde. Salve e feche tudo antes, deixe o notebook na tomada e fique por perto. O app mostra todos os riscos antes de cada teste.

**No dia a dia**
- **Tema Gelo (escuro), Geada (claro) ou automático**, seguindo o Windows.
- **Atualização em um clique:** avisa quando sai versão nova e atualiza sem precisar baixar nada.
- **Novidades e tour:** depois de atualizar, uma janela mostra o que mudou. Na primeira vez, um tour rápido mostra cada parte do app.
- Português, inglês e espanhol.

<p align="center">
<img src="imagens/barra.png" alt="Temperaturas na barra de tarefas"><br>
<img src="imagens/floco.png" width="420" alt="Floco de neve: frio, pingando, derretendo"><br>
<img src="imagens/janela-claro.png" width="640" alt="Tema Geada (claro)">
</p>

## Instalação

1. Baixe o `ColdMonitor-Setup-x.y.z.exe` na página de [versões](https://github.com/LuckCold/coldmonitor/releases/latest).
2. Execute e siga o instalador (escolha o idioma).
3. Pronto: o ColdMonitor abre com o Windows e mostra as temperaturas na barra de tarefas.

### "O Windows protegeu o computador"?

O instalador ainda não tem assinatura digital, então o SmartScreen avisa por ser um programa novo.
Clique em **Mais informações → Executar assim mesmo**. A assinatura é a meta atual das doações.
Para conferir que o arquivo é o original, compare o SHA-256 publicado em cada versão:

```powershell
Get-FileHash .\ColdMonitor-Setup-1.6.0.exe -Algorithm SHA256
```

## Requisitos

- Windows 10 ou 11 (64 bits).
- Permissão de administrador na instalação: a leitura de temperatura da CPU usa o driver
  [PawnIO](https://github.com/namazso/PawnIO.Setup), instalado automaticamente se faltar.
- Testado com AMD Ryzen + NVIDIA. GPUs AMD e Intel são lidas, mas foram menos testadas.

## ♥ Apoie o ColdMonitor

O ColdMonitor é e vai continuar grátis, com todos os recursos liberados. Se ele te ajudou, um café ajuda a
manter o projeto vivo: novas versões, mais sensores e o certificado digital que deixa o instalador assinado.

| | Como apoiar |
|---|---|
| **Pix** (Brasil) | Chave aleatória `224048d0-524f-4e22-91e4-e476c04e3eb9` ou o QR Code abaixo |
| **PayPal** | [Doar em reais (BRL)](https://www.paypal.com/donate/?business=P46ZST56ENYV4&no_recurring=0&item_name=Free+PC+temperature+monitor.+Your+support+keeps+it+free%21+%0A%0AMonitor+de+temperatura+gr%C3%A1tis.+Sua+doa%C3%A7%C3%A3o+mant%C3%A9m+ele+assim%21&currency_code=BRL) · [em dólar (USD)](https://www.paypal.com/donate/?business=P46ZST56ENYV4&no_recurring=0&item_name=Free+PC+temperature+monitor.+Your+support+keeps+it+free%21+%0A%0AMonitor+de+temperatura+gr%C3%A1tis.+Sua+doa%C3%A7%C3%A3o+mant%C3%A9m+ele+assim%21&currency_code=USD) |
| **Buy Me a Coffee** | [buymeacoffee.com/luckcold](https://buymeacoffee.com/luckcold), cartão de qualquer país |

<p align="center">
<img src="imagens/pix.png" width="180" alt="QR Code Pix do ColdMonitor"><br>
<sub>Pix sem valor fixo: você escolhe quanto mandar no app do banco.</sub>
</p>

**Dentro do app:** o botão **♥ Apoiar**, na barra de baixo da janela e no menu do ícone perto do relógio, abre a janela abaixo.

- **Pix:** valores sugeridos (R$ 5, R$ 15, R$ 30 ou outro valor). O QR Code e o "copia e cola" já saem com o valor escolhido.
- **PayPal:** você escolhe a moeda antes de abrir (BRL, USD, EUR ou GBP).
- **Meta:** uma barra mostra quanto falta para a meta atual.

O app pode sugerir um café, no máximo uma vez a cada 60 dias: depois de uma manutenção que esfriou o PC em 3 °C ou mais, ou aos 30 dias de uso. Nunca durante um jogo e nunca na primeira semana. Tem o botão **Não mostrar mais**.

<p align="center">
<img src="imagens/apoiar.png" width="420" alt="Janela Apoiar: Pix com valores, PayPal com moeda e Buy Me a Coffee">
</p>

## Privacidade

Tudo fica no seu PC (`%LOCALAPPDATA%\ColdMonitor`). O ColdMonitor só se conecta à internet para:

- consultar uma vez por semana a [tabela de desempenho](https://github.com/LuckCold/coldmonitor-dados);
- verificar uma vez por dia se há versão nova nesta página (dá para desligar em Configurações);
- ao abrir a janela **Apoiar**, ler a meta atual (no máximo a cada 6 horas), do mesmo repositório da tabela.

Os testes de estabilidade rodam só no seu PC, e os logs deles ficam na pasta `testes`, dentro da mesma
pasta. Nenhuma dessas consultas envia dados seus. A atualização só é instalada quando você clica em
**Atualizar agora**, e o arquivo baixado é conferido pelo SHA-256 antes de instalar.

**Doações:** o QR Code do Pix é gerado no próprio PC, e PayPal e Buy Me a Coffee abrem no navegador.
O ColdMonitor não recebe nem guarda nenhum dado de quem doa.

## Código aberto

O ColdMonitor é software livre, sob a licença [GNU GPL v3](LICENSE). Você pode ler, compilar, modificar
e redistribuir o código, desde que as versões modificadas continuem abertas sob a mesma licença.

- Feito em Python (tkinter), com a LibreHardwareMonitorLib para os sensores e o PresentMon para o FPS.
- Como montar o ambiente, rodar pelo código e gerar o instalador: [DESENVOLVIMENTO.md](DESENVOLVIMENTO.md).
- Encontrou um problema ou tem uma ideia? Abra uma [issue](https://github.com/LuckCold/coldmonitor/issues).

## Componentes de terceiros

[LibreHardwareMonitorLib](https://github.com/LibreHardwareMonitor/LibreHardwareMonitor) (MPL 2.0),
[PawnIO](https://github.com/namazso/PawnIO.Setup),
[PresentMon](https://github.com/GameTechDev/PresentMon) (Intel, MIT),
pythonnet (MIT), psutil (BSD), Pillow (HPND), pystray (LGPL v3), qrcode (BSD), Python (PSF).
A lista acompanha o programa em `TERCEIROS.txt`.

---

<details>
<summary><b>English</b></summary>

**ColdMonitor** shows CPU/GPU temperatures and usage on the taskbar, real in-game FPS with an overlay
(including what limits your game: CPU, GPU or an FPS cap), plain-language health diagnosis, before/after
maintenance comparison, upgrade suggestions based on what actually limits your games, energy cost and a
parts inventory. Games are detected automatically. Dark and light themes. Available in English, Portuguese and Spanish.

[Download the latest version](https://github.com/LuckCold/coldmonitor/releases/latest) ·
Windows 10/11 64-bit · If SmartScreen warns, click **More info → Run anyway**.

**Support ColdMonitor:** it is and will stay free, with every feature unlocked. If it helped you, a coffee keeps the
project alive. Current goal: a code signing certificate, so the installer is signed.
[Buy Me a Coffee](https://buymeacoffee.com/luckcold) ·
[PayPal (USD)](https://www.paypal.com/donate/?business=P46ZST56ENYV4&no_recurring=0&item_name=Free+PC+temperature+monitor.+Your+support+keeps+it+free%21+%0A%0AMonitor+de+temperatura+gr%C3%A1tis.+Sua+doa%C3%A7%C3%A3o+mant%C3%A9m+ele+assim%21&currency_code=USD) ·
or the **♥ Support** button inside the app, where you can also pick EUR or GBP.
The app never receives or stores donor data.

**Open source:** ColdMonitor is free software under the [GNU GPL v3](LICENSE).
Build instructions (in Portuguese): [DESENVOLVIMENTO.md](DESENVOLVIMENTO.md).
</details>

Copyright © LuckCold. Licenciado sob a [GNU GPL v3](LICENSE).
