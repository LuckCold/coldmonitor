# Diagnóstico completo + prompt para IA — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a "Diagnóstico completo" window. It reads 14 days of history and gives a specific probable cause, backed by measured numbers. A button copies a ready-made English prompt to paste into an AI.

**Architecture:** A new UI-free module, `laudo.py`, has three functions:
- `medir()` reads SQLite and returns a dict of measures.
- `concluir()` turns those measures into `analise.Achado` objects.
- `prompt_ia()` builds the English text.

`monitor_saude.py` gets a button in the Saúde tab footer and a `Toplevel` window that shows the achados and copies the prompt.

**Tech Stack:** Python 3.13, sqlite3, tkinter, `unittest` (stdlib; pytest is not installed, so we do not add a dependency).

**Spec:** `docs/superpowers/specs/2026-12-04-diagnostico-completo-design.md`

## Global Constraints

- Offline only: no network calls, no server, no API key.
- The prompt is **always in English**, never passed through `t()`. It asks the AI to reply in the app's language.
- The prompt never contains: user name, folder paths (`C:\`, `Users\`, `cfg["jogos_caminhos"]`), e-mail, installation ID. Game names go in without `.exe`.
- Every achado text cites at least one measured number. With too little data, say "dados insuficientes" and say how much is missing.
- Actions are listed from free to paid.
- UI strings use `t("texto em PT")`, with EN and ES entries in `traducoes.py`.
- Version goes from `1.7.3` to `1.8.0`, with an entry in `novidades.py`. The internal version must stay > 1.4.0.
- Tests: `python -m unittest discover -s testes -v`, run from the repo root.

## Review Focus

1. **Running without admin:** `cpu_w` is `None` in every sample. `c_por_w` must come out `None`, rules that depend on it must not fire, and nothing may crash. Test in Task 2.
2. **Empty history or no games:** returns only `laudo_poucos_dados`. Test in Task 2.
3. **Constant power** (every sample at the same W): the regression would divide by zero, so it must return `None`. Test in Task 1.
4. **`cfg` holds `jogos_caminhos` with full paths and the user name:** none of it may reach the prompt. Test in Task 3.
5. **`pecas_dados` is `None` or has the key `"erro"`** (inventory not loaded yet): the prompt uses "unknown" and does not crash. Test in Task 3.

---

### Task 1: `laudo.medir` — measures from history

**Files:**
- Create: `laudo.py`
- Create: `testes/__init__.py` (empty), `testes/sintetico.py`, `testes/test_laudo_medir.py`

**Interfaces:**
- Consumes: `analise.Historico(caminho: Path)`, `analise.Tendencia(hist).comparar(campo_t, campo_w, ref, atual) -> (dif|None, n)`, `Tendencia.antes_depois(ts) -> [(nome, linhas, dif)]`, `hist.manutencoes() -> [(ts, nota)]`.
- Produces:
  - `laudo.medir(hist, cfg: dict, dias: int = 14, agora: float | None = None) -> dict`, with exactly these keys:
    - `dias`, `amostras`, `amostras_jogo`, `horas_jogo`;
    - `limites: {"cpu": int, "gpu": int}` (from `cfg["limite_cpu"]` / `cfg["limite_gpu"]`);
    - `cpu` / `gpu`: `{max, mediana, p95, pct_acima, c_por_w, teto_w, temp_no_teto, uso_quente, pct_limitando, ociosa}`;
    - `manutencao: None | {"ts", "nota", "efeito": {"CPU": float|None, "GPU": float|None}}`;
    - `tendencia: {"CPU": float|None, "GPU": float|None}`;
    - `jogos: [{"jogo", "horas", "cpu_med", "gpu_med", "cpu_w_med", "gpu_w_med"}]` (top 5 by hours, `jogo` without `.exe`);
    - `sessoes: [{"jogo", "inicio", "min", "cpu_max", "cpu_med", "gpu_max", "gpu_med", "cpu_uso", "gpu_uso", "fps"}]` (last 10, `jogo` without `.exe`).
    - Any value with no data is `None`.
  - `testes/sintetico.py`:
    - `criar_hist(dirpath) -> Historico`;
    - `gerar(hist, perfil: str, horas: float, inicio: float, jogo="jogo.exe", com_watts=True)`. It inserts one sample every 10 s and one row in `sessoes`. Fixed profiles:

| perfil | cpu_temp | cpu_w | cpu_uso | gpu_temp | gpu_w |
|---|---|---|---|---|---|
| `cooler_fraco` | `27 + 0.85*w` | cycles 30→78 | 35 | 70 | 150 |
| `gabinete` | `55 + 0.45*w` | 30→78 | 40 | 86 | 160 |
| `carga_legitima` | `60 + 0.35*w` | 30→78 | 95 | 65 | 120 |
| `frio` | `40 + 0.4*w` | 30→78 | 30 | 62 | 120 |

Definitions:
- `pct_acima`: % of in-game samples with temp ≥ limit.
- `uso_quente`: median usage among those samples.
- `teto_w`: p98 of the power readings.
- `c_por_w`: slope of a least-squares line of temp × W, using samples with W ≥ 15. Returns `None` if there are fewer than 60 points or the W spread (max − min) is < 20.
- `temp_no_teto`: that line evaluated at `teto_w`.
- `pct_limitando`: % of in-game samples with `lim_cpu > 0` / `lim_gpu > 0`.
- `ociosa`: median temp with usage < 10 and `jogo IS NULL`.
- `tendencia`: `Tendencia.comparar(ref=(agora-14d, agora-7d), atual=(agora-7d, agora))`.
- `manutencao.efeito`: from `antes_depois(last ts)`.

- [ ] **Step 1: Write the failing tests** in `testes/test_laudo_medir.py`:
  - `test_cooler_fraco_inclinacao`: 2 h of `cooler_fraco` gives `0.80 <= m["cpu"]["c_por_w"] <= 0.90`, `75 <= m["cpu"]["teto_w"] <= 78`, `m["cpu"]["pct_acima"] > 5` (limit 85), `m["cpu"]["uso_quente"] == 35`.
  - `test_sem_watts`: `com_watts=False` gives `m["cpu"]["c_por_w"] is None` and `m["cpu"]["teto_w"] is None`.
  - `test_potencia_constante`: samples all at 50 W give `c_por_w is None`.
  - `test_jogo_sem_exe`: `m["sessoes"][0]["jogo"] == "jogo"` and `m["jogos"][0]["jogo"] == "jogo"`.
  - `test_fora_da_janela`: samples from 20 days ago do not count (`amostras == 0`).
- [ ] **Step 2: Run them and confirm they fail.** Run `python -m unittest testes.test_laudo_medir -v`. Expected: `ModuleNotFoundError: laudo`.
- [ ] **Step 3: Implement `testes/sintetico.py` and `laudo.medir`.** Use SQL plus `statistics` (no numpy). Put the constants at the top of `laudo.py`: `MIN_PONTOS_REG = 60`, `MIN_FAIXA_W = 20`.
- [ ] **Step 4: Run them and confirm they pass.** Same command. Expected: `OK`.
- [ ] **Step 5: Commit.** `git add laudo.py testes/ && git commit -m "Laudo: medidas do historico (C/W, teto, limitacao, manutencao)"`

### Task 2: `laudo.concluir` — rules → probable cause

**Files:**
- Modify: `laudo.py`
- Create: `testes/test_laudo_regras.py`

**Interfaces:**
- Consumes: the `medir()` dict (Task 1); `analise.Achado(nivel, titulo, texto, acao, chave)`; `analise.NIVEIS`; `idiomas.t`, `idiomas.data`.
- Produces: `laudo.concluir(m: dict, manuais: dict, placa_ao_vivo: float | None = None) -> list[Achado]`, sorted by `NIVEIS`. Fixed keys:
  - `laudo_poucos_dados`
  - `laudo_cooler_cpu`
  - `laudo_gabinete`
  - `laudo_gpu`
  - `laudo_carga_cpu` / `laudo_carga_gpu`
  - `laudo_tendencia_CPU` / `laudo_tendencia_GPU`
  - `laudo_ok`

Constants (calibrate with the real DB in Step 5, staying within these ranges):

| Constante | Valor inicial |
|---|---|
| `MIN_AMOSTRAS_JOGO` | 90 (15 min) |
| `PCT_QUENTE` | 5 |
| `CPW_ALTO_CPU` | 0.6 (0.5–0.7) |
| `CPW_ALTO_GPU` | 0.35 |
| `USO_BAIXO` | 60 |
| `TENDENCIA_ALTA` | 5 |
| `MELHORA_PEQUENA` | −5 |

Rules, evaluated in this order:
1. If `amostras_jogo < MIN_AMOSTRAS_JOGO`, return **only** `laudo_poucos_dados` (info). The text gives the missing minutes: `(MIN − n) * 10 / 60`, rounded up.
2. `cpu_quente = cpu.pct_acima >= PCT_QUENTE`, same for `gpu_quente`.
3. `laudo_gabinete` (atencao): `cpu_quente and gpu_quente`, or `placa_ao_vivo >= 75`.
4. `laudo_cooler_cpu`: `cpu_quente and not gpu_quente and c_por_w >= CPW_ALTO_CPU and (uso_quente is None or uso_quente < USO_BAIXO)`.
   - Level `critico` if `cpu.p95 >= limite+5`, otherwise `atencao`.
   - The text cites `max`, `uso_quente`, `teto_w` and `c_por_w`.
   - If `manutencao.efeito["CPU"]` exists and is `> MELHORA_PEQUENA`, add the sentence about the maintenance on `{data}` improving only `{d}` °C.
   - Action, cheapest first: "Estado máximo do processador em 99% nas Opções de energia (desliga o boost) → conferir a curva da ventoinha na BIOS e a montagem do cooler → cooler torre de 4 heatpipes."
   - If `manuais.get("cooler")` is empty, append to the action: "Preencha o modelo do cooler em Meu PC."
5. `laudo_gpu` (atencao): `gpu_quente and not cpu_quente and gpu.c_por_w >= CPW_ALTO_GPU`.
6. `laudo_carga_{cpu|gpu}` (info): the component is hot, but no rule 3–5 fired for it and `c_por_w` is low or `None`. Action: limit FPS or boost.
7. `laudo_tendencia_{X}` (atencao): `tendencia[X] >= TENDENCIA_ALTA`.
8. If nothing at the `critico`/`atencao`/`info` levels fired, return `laudo_ok` (ok), citing `cpu.max` and `gpu.max`.

- [ ] **Step 1: Write the failing tests** with the `sintetico` profiles (2 h each, limits 85/83):
  - `test_cooler_fraco`: the keys include `laudo_cooler_cpu` and do not include `laudo_gabinete`, and the text contains `"35"` (the usage).
  - `test_gabinete`: `laudo_gabinete` is present and `laudo_cooler_cpu` is absent.
  - `test_carga_legitima`: `laudo_carga_cpu` is present and `laudo_cooler_cpu` is absent.
  - `test_frio`: the keys are exactly `["laudo_ok"]`.
  - `test_poucos_dados`: 5 min of `cooler_fraco` gives exactly `["laudo_poucos_dados"]`.
  - `test_sem_watts`: `cooler_fraco` with `com_watts=False` has no `laudo_cooler_cpu` and does not crash.
  - `test_cooler_vazio_pede_modelo`: with `manuais={"cooler": ""}`, the `laudo_cooler_cpu` action contains `"Meu PC"`.
  - `test_banco_real` (`@skipUnless` `%LOCALAPPDATA%\ColdMonitor\historico.db` exists): copy it to a temp dir, then run `medir` + `concluir` with `agora` = the DB's `MAX(ts)`. `laudo_cooler_cpu` must be present.
- [ ] **Step 2: Run them and confirm they fail.** Run `python -m unittest testes.test_laudo_regras -v`. Expected: `AttributeError: concluir`.
- [ ] **Step 3: Implement `concluir`** with the texts in PT via `t()`, in the tone of `analise.Diagnostico`.
- [ ] **Step 4: Run them and confirm they pass.** Expected: `OK`. `test_banco_real` may be skipped.
- [ ] **Step 5: Calibrate.** If `test_banco_real` fails, adjust only `CPW_ALTO_CPU` within 0.5–0.7. The synthetic tests must stay green.
- [ ] **Step 6: Commit.** `git commit -am "Laudo: regras de causa provavel"` (also `git add testes/test_laudo_regras.py`).

### Task 3: `laudo.prompt_ia` — prompt in English

**Files:**
- Modify: `laudo.py`
- Create: `testes/test_laudo_prompt.py`

**Interfaces:**
- Consumes: the `medir()` dict, the `concluir()` list, and `pecas_dados` (format from `pecas.coletar()`: `cpu[{nome, nucleos, threads}]`, `gpu[{nome}]` filtered by `pecas._gpus`, `placa{fabricante, modelo}`, `ram[{bytes, mhz, mhz_atual}]`, `so{nome, build}`), or `None`, or `{"erro": ...}`.
- Produces: `laudo.prompt_ia(m: dict, achados: list, pecas_dados: dict | None, manuais: dict, idioma: str) -> str`. `idioma` maps as `{"pt": "Brazilian Portuguese", "en": "English", "es": "Spanish"}`.

The text has these sections, in order, with these exact headers: `## Request`, `## Hardware`, `## Measurements (last {dias} days)`, `## Recent gaming sessions`, `## Maintenance`, `## ColdMonitor's hypotheses (verify, don't assume)`, `## If you need more info, ask me about`.

The first section must contain:
- "You are a PC hardware troubleshooting expert";
- "Reply in {language}";
- "Do not invent data";
- "most likely cause", "how to confirm it", "fixes ordered from free to most expensive".

The Measurements section has: CPU and GPU (all the fields from `medir`, with units), the limits, hours/samples, the trend, and the `jogos` table. Missing pieces show up as `unknown`. Numbers use a `.` decimal separator (no `idiomas.n`). Hypotheses use `achado.chave` mapped to fixed English phrases (do not translate `titulo`).

- [ ] **Step 1: Write the failing tests:**
  - `test_secoes_e_idioma`: all 7 headers are present, and `"Reply in Brazilian Portuguese"` appears for `idioma="pt"`.
  - `test_sem_dados_pessoais`: `cfg` has `jogos_caminhos` with `C:\\Users\\fulano\\...`, a session has `jogo="Dark Hours.exe"`. The prompt has none of `"C:\\"`, `"Users"`, `"fulano"`, `".exe"`, and does contain `"Dark Hours"`.
  - `test_pecas_ausentes`: with `pecas_dados=None` and `{"erro": "x"}`, the prompt contains `"CPU: unknown"` and does not raise.
  - `test_cooler_manual`: `manuais={"cooler": "Wraith Stealth"}` puts `"Cooler: Wraith Stealth"` in the prompt; an empty value gives `"Cooler: unknown"`.
  - `test_numeros_ponto`: the `c_por_w` 0.85 shows up as `"0.85"`, even with the language set to `pt`.
- [ ] **Step 2: Run them and confirm they fail.** Run `python -m unittest testes.test_laudo_prompt -v`. Expected: `AttributeError: prompt_ia`.
- [ ] **Step 3: Implement `prompt_ia`.**
- [ ] **Step 4: Run them and confirm they pass.** Expected: `OK`.
- [ ] **Step 5: Commit.** `git add testes/test_laudo_prompt.py && git commit -am "Laudo: prompt em ingles para IA"`

### Task 4: UI window, translations and version

**Files:**
- Modify: `monitor_saude.py`:
  - footer of `montar_saude` (~1938);
  - extract the card loop from `mostrar_saude` (~2307–2324);
  - `VERSAO` (line 56).
- Modify: `traducoes.py` (`EN` and `ES`), `novidades.py`.
- Create: `testes/test_traducoes_laudo.py`.

**Interfaces:**
- Consumes: `laudo.medir/concluir/prompt_ia`, `self.hist`, `self.cfg`, `self.pecas_dados`, `self.cfg["pecas_manuais"]`, `idiomas.atual()`. `placa_ao_vivo` is the last live sample's `placa_temp`, if the app keeps one.
- Produces:
  - `App._cards_achados(self, pai, achados, limite=None, largura=430)`: the current card loop, moved into a method. `mostrar_saude` calls it with `limite=6`.
  - `App.janela_laudo(self)`.

- [ ] **Step 1: Write the failing test** `test_chaves_traduzidas`. Parse `laudo.py` and `monitor_saude.janela_laudo` with `ast`, collect the string literals passed as the first argument of `t(...)`, and assert that each one is in `traducoes.EN` and in `traducoes.ES`, with the same `{placeholders}`.
- [ ] **Step 2: Run it and confirm it fails.** Run `python -m unittest testes.test_traducoes_laudo -v`. Expected: FAIL, listing the missing keys.
- [ ] **Step 3: Extract `_cards_achados`.** `mostrar_saude` must keep the same look (manual check in Step 7).
- [ ] **Step 4: Add the window.**
  - Button `t("Diagnóstico completo")` in the footer, next to "Antes e depois".
  - `janela_laudo`: a `Toplevel` like `janela_antes_depois` (`barra_titulo_escura`, `transient`, `geometry("660x600")`). Window title: `t("Diagnóstico completo")`. Contents:
    - a summary line `t("Últimos {d} dias: {h} h de jogo, {n} leituras")`;
    - a scrollable area (Canvas + Frame) with `_cards_achados(..., largura=560)`;
    - a CARD block at the bottom: title `t("Quer uma segunda opinião?")`, button `t("Copiar prompt para IA")` (`clipboard_clear`/`clipboard_append`, then the label switches to `t("Copiado! Cole no ChatGPT, Claude ou outra IA.")`), and a muted note `t("O texto leva peças, temperaturas e nomes dos jogos. Não leva seu nome, pastas nem e-mail.")`.
  - `medir` runs on the main thread (14 days ≈ 120k rows; it is fast and avoids SQLite across threads).
- [ ] **Step 5: Translate.** Add every new string from `laudo.py` and the window to `EN` and `ES`.
- [ ] **Step 6: Bump the version.** Set `VERSAO = "1.8.0"`. Add a `("1.8.0", [("Diagnóstico completo", "...")], None)` entry at the top of `NOVIDADES`, with its translation. Run `python -m unittest discover -s testes -v`. Expected: `OK` (`test_banco_real` may be skipped).
- [ ] **Step 7: Check in the real app.** Open with `pythonw monitor_saude.py` (as admin), go to Saúde, then Diagnóstico completo. Check that:
  - the cooler card appears with real numbers;
  - "Copiar prompt para IA" pastes into Notepad with the 7 sections and no `C:\`;
  - the Saúde cards look the same as before.
- [ ] **Step 8: Commit.** `git add testes/test_traducoes_laudo.py && git commit -am "Diagnostico completo: janela, prompt para IA, traducoes e versao 1.8.0"`
