import tempfile
import unittest

import laudo
from tests.sintetico import criar_hist, gerar

CFG = {"limite_cpu": 85, "limite_gpu": 83}
AGORA = 1_800_000_000.0


class MedirTeste(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.hist = criar_hist(self.tmp.name)

    def tearDown(self):
        self.hist.db.close()
        self.tmp.cleanup()

    def medir(self):
        return laudo.medir(self.hist, CFG, agora=AGORA)

    def test_cooler_fraco_inclinacao(self):
        gerar(self.hist, "cooler_fraco", 2, AGORA - 3 * 3600)
        m = self.medir()
        self.assertTrue(0.80 <= m["cpu"]["c_por_w"] <= 0.90, m["cpu"]["c_por_w"])
        self.assertTrue(75 <= m["cpu"]["teto_w"] <= 78, m["cpu"]["teto_w"])
        self.assertGreater(m["cpu"]["pct_acima"], 5)
        self.assertEqual(m["cpu"]["uso_quente"], 35)

    def test_sem_watts(self):
        gerar(self.hist, "cooler_fraco", 2, AGORA - 3 * 3600, com_watts=False)
        m = self.medir()
        self.assertIsNone(m["cpu"]["c_por_w"])
        self.assertIsNone(m["cpu"]["teto_w"])

    def test_potencia_constante(self):
        gerar(self.hist, "cooler_fraco", 2, AGORA - 3 * 3600, watts_fixo=50)
        self.assertIsNone(self.medir()["cpu"]["c_por_w"])

    def test_jogo_sem_exe(self):
        gerar(self.hist, "frio", 1, AGORA - 2 * 3600)
        m = self.medir()
        self.assertEqual(m["sessoes"][0]["jogo"], "jogo")
        self.assertEqual(m["jogos"][0]["jogo"], "jogo")

    def test_fora_da_janela(self):
        gerar(self.hist, "frio", 1, AGORA - 20 * 86400)
        self.assertEqual(self.medir()["amostras"], 0)


if __name__ == "__main__":
    unittest.main()
