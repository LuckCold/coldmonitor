import ast
import string
import unittest
from pathlib import Path

import traducoes

RAIZ = Path(__file__).resolve().parent.parent


def _textos_t(no):
    """Literais passados como 1o argumento de t(...) dentro de um no da AST."""
    for x in ast.walk(no):
        if (isinstance(x, ast.Call) and isinstance(x.func, ast.Name) and x.func.id == "t"
                and x.args and isinstance(x.args[0], ast.Constant) and isinstance(x.args[0].value, str)):
            yield x.args[0].value


def _campos(texto):
    return {c[1] for c in string.Formatter().parse(texto) if c[1]}


def _funcao(arvore, nome):
    for x in ast.walk(arvore):
        if isinstance(x, ast.FunctionDef) and x.name == nome:
            return x
    raise AssertionError(f"{nome} nao encontrada")


class TraducoesLaudoTeste(unittest.TestCase):
    def test_chaves_traduzidas(self):
        laudo = ast.parse((RAIZ / "laudo.py").read_text(encoding="utf-8"))
        app = ast.parse((RAIZ / "monitor_saude.py").read_text(encoding="utf-8"))
        textos = set(_textos_t(laudo)) | set(_textos_t(_funcao(app, "janela_laudo")))
        textos.add("Diagnóstico completo")
        faltando = []
        for nome, tabela in (("EN", traducoes.EN), ("ES", traducoes.ES)):
            for txt in sorted(textos):
                if txt not in tabela:
                    faltando.append(f"{nome}: {txt}")
                elif _campos(tabela[txt]) != _campos(txt):
                    faltando.append(f"{nome} (placeholders): {txt}")
        self.assertEqual(faltando, [], "\n".join(faltando))


if __name__ == "__main__":
    unittest.main()
