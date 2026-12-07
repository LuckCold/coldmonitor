import os
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path

import laudo
from analise import Historico
from tests.sintetico import criar_hist, gerar

CFG = {"limite_cpu": 85, "limite_gpu": 83}
AGORA = 1_800_000_000.0
BANCO_REAL = Path(os.environ.get("LOCALAPPDATA", "")) / "ColdMonitor" / "historico.db"


class RegrasTeste(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.hist = criar_hist(self.tmp.name)

    def tearDown(self):
        self.hist.db.close()
        self.tmp.cleanup()

    def concluir(self, perfil, horas=2, manuais=None, **kw):
        gerar(self.hist, perfil, horas, AGORA - 3 * 3600, **kw)
        m = laudo.medir(self.hist, CFG, agora=AGORA)
        return laudo.concluir(m, manuais if manuais is not None else {"cooler": "Wraith Stealth"})

    @staticmethod
    def chaves(achados):
        return [a.chave for a in achados]

    def test_cooler_fraco(self):
        achados = self.concluir("cooler_fraco")
        ch = self.chaves(achados)
        self.assertIn("laudo_cooler_cpu", ch)
        self.assertNotIn("laudo_gabinete", ch)
        a = next(x for x in achados if x.chave == "laudo_cooler_cpu")
        self.assertIn("35", a.texto)

    def test_gabinete(self):
        ch = self.chaves(self.concluir("gabinete"))
        self.assertIn("laudo_gabinete", ch)
        self.assertNotIn("laudo_cooler_cpu", ch)

    def test_carga_legitima(self):
        ch = self.chaves(self.concluir("carga_legitima"))
        self.assertIn("laudo_carga_cpu", ch)
        self.assertNotIn("laudo_cooler_cpu", ch)

    def test_frio(self):
        self.assertEqual(self.chaves(self.concluir("frio")), ["laudo_ok"])

    def test_poucos_dados(self):
        self.assertEqual(self.chaves(self.concluir("cooler_fraco", horas=5 / 60)), ["laudo_poucos_dados"])

    def test_historico_vazio(self):
        m = laudo.medir(self.hist, CFG, agora=AGORA)
        self.assertEqual(self.chaves(laudo.concluir(m, {})), ["laudo_poucos_dados"])

    def test_sem_watts(self):
        ch = self.chaves(self.concluir("cooler_fraco", com_watts=False))
        self.assertNotIn("laudo_cooler_cpu", ch)

    def test_sem_temperatura_cpu_nao_diz_ok(self):
        ch = self.chaves(self.concluir("cooler_fraco", com_temp_cpu=False))
        self.assertNotIn("laudo_ok", ch)
        self.assertIn("laudo_sem_temp_cpu", ch)

    def test_cooler_vazio_pede_modelo(self):
        achados = self.concluir("cooler_fraco", manuais={"cooler": ""})
        a = next(x for x in achados if x.chave == "laudo_cooler_cpu")
        self.assertIn("Meu PC", a.acao)


@unittest.skipUnless(BANCO_REAL.exists(), "sem historico.db real")
class BancoRealTeste(unittest.TestCase):
    def test_banco_real(self):
        with tempfile.TemporaryDirectory() as tmp:
            copia = Path(tmp) / "historico.db"
            fonte = sqlite3.connect(f"file:{BANCO_REAL}?mode=ro", uri=True)
            destino = sqlite3.connect(str(copia))
            fonte.backup(destino)
            fonte.close()
            destino.close()
            hist = Historico(copia)
            try:
                agora = hist.db.execute("SELECT MAX(ts) FROM amostras").fetchone()[0]
                m = laudo.medir(hist, CFG, agora=agora)
                ch = [a.chave for a in laudo.concluir(m, {})]
                self.assertIn("laudo_cooler_cpu", ch, (ch, m["cpu"]))
            finally:
                hist.db.close()


if __name__ == "__main__":
    unittest.main()
