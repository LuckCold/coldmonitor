# Diagnóstico completo + prompt para IA — design

Data: 2026-12-04

## Por quê

As respostas atuais do app são genéricas. Exemplo: "CPU superaquecendo → limpe a poeira, troque a pasta e, se persistir, o cooler é fraco". O usuário quer um diagnóstico como o que o Claude fez à mão com o `historico.db`: cruzar sessões, potência, temperatura, uso e manutenções, e apontar **a** causa provável com os números do próprio PC.

Exemplo real (PC do Lucas, Ryzen 7 5700X + RTX 3060):
- A CPU chega a 93 °C usando só 35% da carga e no limite de potência de ~78 W.
- A temperatura sobe ~0,85 °C por watt.
- A pasta nova melhorou só 3 °C.
- A GPU fica em 74 °C, então o gabinete não é o problema.
- Conclusão: o cooler da CPU é pequeno para ela.

## Objetivos

1. **Diagnóstico por regras (A):** o app analisa os últimos 14 dias de histórico e mostra achados específicos, com números reais, causa provável e ações em ordem (da grátis para a que custa). Tudo offline e grátis.
2. **Botão "Copiar prompt para IA" (C):** gera um prompt pronto, **em inglês**, com o resumo das medidas, as peças e as sessões. O usuário cola no ChatGPT, Claude etc. O prompt pede a resposta no idioma do app.

## Fora do escopo

- Chamar uma IA de dentro do app, ter servidor, usar Supabase ou chave de API (isso é o caminho B, que pode vir depois e reaproveitar o mesmo resumo).
- Mudar o diagnóstico ao vivo (`analise.Diagnostico`). O máximo permitido é ele apontar para o diagnóstico completo.
- Gravar rotação das ventoinhas no histórico (hoje ela não é gravada; fica para depois).

## O que não pode acontecer (anti-objetivos)

- Dizer uma causa com certeza quando os dados são poucos. Sem amostras suficientes, o app diz "dados insuficientes" e quanto falta.
- Pôr dado pessoal no prompt: nome de usuário, caminhos de pasta, e-mail, chave/ID de instalação. Nomes dos jogos (sem `.exe` e sem caminho) podem ir.
- Texto genérico. Todo achado cita pelo menos um número medido.

## Abordagens consideradas

| | Abordagem | Troca |
|---|---|---|
| **A + C (escolhida)** | regras offline + prompt para colar numa IA | custo zero, sem servidor, privacidade nas mãos do usuário; regras só cobrem casos previstos (a IA externa cobre o resto) |
| B | A + IA no servidor (Supabase → Claude) | lida com casos raros sozinho, mas custa por análise, cresce com os usuários, exige LGPD e manter servidor |
| A só | regras offline | sem saída para casos estranhos |

O Lucas escolheu A + C. B fica como evolução futura usando o mesmo resumo.

## Design

### Novo módulo `laudo.py` (sem interface, como o `analise.py`)

- `medir(hist, cfg, dias=14) -> dict`: calcula as medidas a partir de `amostras`, `sessoes` e `manutencoes`.
- `concluir(medidas, manuais, placa_ao_vivo=None) -> [analise.Achado]`: aplica as regras e devolve achados com nível, título, texto com números e ação.
- `prompt_ia(medidas, achados, pecas_dados, manuais, idioma) -> str`: monta o texto em inglês.

#### Medidas (para CPU e GPU, separadas)

- Temperatura máxima, mediana e p95 **em jogo**, e % do tempo de jogo acima do limite configurado (`limite_cpu` / `limite_gpu`).
- **°C por watt:** regressão linear de temperatura × potência (`cpu_w` / `gpu_w`) nas amostras com potência ≥ 15 W. Devolve a inclinação e a temperatura prevista no teto de potência.
- **Teto de potência:** o p98 de `cpu_w`. Serve para mostrar que a CPU está no limite de fábrica, não "puxando demais".
- **Quente com pouca carga:** temperatura mediana quando está acima do limite × uso mediano nesses momentos.
- **Limitação:** % das amostras em jogo com `lim_cpu` / `lim_gpu`.
- **Temperatura ociosa:** mediana com uso < 10% e fora de jogo.
- **Efeito da manutenção:** reaproveita `Tendencia.antes_depois()` na última manutenção.
- **Tendência no tempo:** reaproveita `Tendencia.comparar()`.
- **Por jogo:** quais jogos esquentam mais (mediana de temperatura e potência por jogo).
- **Quantidade de dados:** amostras e horas de jogo. Abaixo do mínimo, as regras correspondentes não disparam.

#### Regras → causa provável (cada uma vira um `Achado`)

1. **Cooler da CPU fraco para essa CPU:** CPU acima do limite em jogo + °C/W alto + uso baixo nos picos + (se houve manutenção) melhora pequena + GPU dentro do limite.
2. **Pouca ventilação no gabinete:** CPU **e** GPU quentes ao mesmo tempo. O sensor da placa (`placa_temp`) não fica no histórico, então só entra se vier da amostra ao vivo (≥ 75 °C).
3. **Poeira ou pasta envelhecendo:** tendência de alta com a mesma carga (já existe no `Tendencia`; aqui entra junto na conclusão).
4. **Carga alta legítima:** quente só com uso/potência alta e °C/W normal. A recomendação é limitar FPS ou o boost, não trocar peça.
5. **GPU quente** (análogo à regra 1, para a GPU): °C/W da GPU alto, ventoinhas e pasta da placa.
6. **Tudo certo:** nada passou do limite → achado "ok" com os números.

Ações sempre em ordem de custo. Exemplo para a regra 1:
1. Estado máximo do processador em 99% (desliga o boost).
2. Conferir a curva da ventoinha na BIOS e a montagem do cooler.
3. Cooler torre de 4 heatpipes.

Se o campo manual "cooler" (`pecas_manuais`) estiver vazio, o achado pede para preenchê-lo.

**Limiares** (°C/W "alto", mínimos de amostras etc.) ficam como constantes no topo do `laudo.py`. O ponto de partida é calibrar com o `historico.db` do Lucas: o 5700X com 0,85 °C/W tem que disparar a regra 1, e um cooler torre comum fica por volta de 0,35–0,45 °C/W.

### Prompt para IA (inglês)

Seções do texto:
1. Pedido: "You are a PC hardware troubleshooting expert…"; identificar a causa mais provável, dizer como confirmar e listar as correções da mais barata para a mais cara, sem inventar dados; responder em `<idioma do app>`.
2. Peças: CPU, GPU, placa-mãe, RAM, fonte/cooler/gabinete (manuais ou "unknown"), Windows.
3. Medidas da seção acima, em tabela de texto.
4. Últimas 10 sessões de jogo (jogo, duração, CPU/GPU máx./média, uso, FPS).
5. Manutenções (data + itens) e efeito medido.
6. O que o ColdMonitor concluiu (títulos dos achados), marcado como "hypothesis to verify".
7. Perguntas que a IA pode fazer de volta (por exemplo, modelo do cooler, posição das ventoinhas).

O texto é sempre em inglês, sem passar por `t()`.

### Interface

- Aba **Saúde**, rodapé "Manutenção e tendência": novo botão **"Diagnóstico completo"**.
- Ele abre uma janela (mesmo estilo das outras `Toplevel`) com:
  - uma linha de resumo ("Últimos 14 dias: 12 h de jogo, 9.900 leituras");
  - a lista de achados (mesmo visual da aba Saúde);
  - um bloco **"Quer uma segunda opinião?"** com o botão **"Copiar prompt para IA"**, que copia para a área de transferência e mostra "Copiado! Cole no ChatGPT, Claude ou outra IA.";
  - uma linha dizendo o que vai no texto e o que não vai.
- Textos novos em PT/EN/ES no `traducoes.py`.

### Testes

O projeto não tem suíte de testes. Vamos criar testes em `testes/` com `unittest` (pytest não está instalado) com um `historico.db` sintético em memória e estes casos:
- cooler fraco;
- gabinete quente;
- carga legítima;
- dados insuficientes;
- prompt sem caminhos nem nome de usuário.

## Decisões minhas (o Lucas pode mudar)

- Janela de 14 dias.
- Botão na aba Saúde (não na aba Jogos).
- Nome do módulo `laudo.py`.
- Testes com `unittest`, da biblioteca padrão, sem dependência nova.
- Nomes de jogos vão no prompt.
- Versão nova e entrada no `novidades.py` entram no plano de implementação.

- As peças vêm do inventário que o app já carregou (`pecas`). Se ainda não carregou, elas vão como "unknown" no prompt.

## Para quem for construir decidir

Valores exatos dos limiares (dentro da calibragem acima), layout fino da janela e texto exato de cada achado (seguindo o tom dos textos atuais).
