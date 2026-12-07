import tempfile
import unittest

import laudo
from tests.sintetico import criar_hist, gerar

CFG = {"limite_cpu": 85, "limite_gpu": 83,
       "jogos_caminhos": {"dark hours.exe": "C:\\Users\\fulano\\Games\\Dark Hours.exe"}}
AGORA = 1_800_000_000.0
PECAS = {"cpu": [{"nome": "AMD Ryzen 7 5700X 8-Core Processor", "nucleos": 8, "threads": 16}],
         "gpu": [{"nome": "NVIDIA GeForce RTX 3060"}],
         "placa": {"fabricante": "ASUSTeK COMPUTER INC.", "modelo": "PRIME A320M-K/BR"},
         "ram": [{"bytes": 8 * 2**30, "mhz": 3200, "mhz_atual": 2666}],
         "so": {"nome": "Windows 11 Home", "build": "26300"}}
SECOES = ("## Request", "## Hardware", "## Measurements (last 14 days)", "## Recent gaming sessions",
          "## Maintenance", "## ColdMonitor's hypotheses (verify, don't assume)",
          "## If you need more info, ask me about")


class PromptTeste(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.hist = criar_hist(self.tmp.name)
        gerar(self.hist, "cooler_fraco", 2, AGORA - 3 * 3600,
              jogo="C:\\Users\\fulano\\Games\\Dark Hours.exe")
        self.m = laudo.medir(self.hist, CFG, agora=AGORA)
        self.achados = laudo.concluir(self.m, {})

    def tearDown(self):
        self.hist.db.close()
        self.tmp.cleanup()

    def prompt(self, pecas=PECAS, manuais=None, idioma="pt"):
        return laudo.prompt_ia(self.m, self.achados, pecas, manuais or {}, idioma)

    def test_secoes_e_idioma(self):
        p = self.prompt()
        for s in SECOES:
            self.assertIn(s, p)
        self.assertIn("Reply in Brazilian Portuguese", p)
        self.assertIn("Reply in Spanish", self.prompt(idioma="es"))

    def test_sem_dados_pessoais(self):
        p = self.prompt()
        for proibido in ("C:\\", "Users", "fulano", ".exe"):
            self.assertNotIn(proibido, p)
        self.assertIn("Dark Hours", p)

    def test_pecas_ausentes(self):
        for pecas in (None, {"erro": "x"}):
            self.assertIn("CPU: unknown", self.prompt(pecas=pecas))

    def test_cooler_manual(self):
        self.assertIn("Cooler: Wraith Stealth", self.prompt(manuais={"cooler": "Wraith Stealth"}))
        self.assertIn("Cooler: unknown", self.prompt(manuais={"cooler": ""}))

    def test_numeros_ponto(self):
        p = self.prompt()
        cpw = f"{self.m['cpu']['c_por_w']:.2f}"
        self.assertIn(cpw, p)
        self.assertNotIn(cpw.replace(".", ","), p)

    def test_nota_livre_da_manutencao_nao_vai(self):
        self.m["manutencao"] = {"ts": AGORA - 3600, "nota": "Limpeza de poeira; pedi pro Fulano trocar",
                                "efeito": {"CPU": -4.0, "GPU": None}}
        p = self.prompt()
        self.assertNotIn("Fulano", p)
        self.assertIn("dust cleaning, other (user note)", p)

    def test_hipotese_em_ingles(self):
        self.assertIn("CPU cooler undersized", self.prompt())


if __name__ == "__main__":
    unittest.main()
