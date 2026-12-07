"""O que ha de novo em cada versao: aparece uma vez, na primeira abertura depois de atualizar.

Para uma versao nova: acrescente uma entrada em NOVIDADES (a mais nova primeiro), com os textos em
portugues, e as traducoes em traducoes.py. A entrada so aparece quando VERSAO (monitor_saude.py)
chegar ao numero dela.
"""

# versao, itens (titulo, texto), botao de acao opcional (texto, aba que ele abre; None = abre o tour)
NOVIDADES = [
    ("1.8.0", [
        ("Diagnóstico completo",
         "Na aba Saúde, o botão Diagnóstico completo analisa os últimos 14 dias e aponta a causa provável do calor com os números do seu PC: cooler fraco, pouca ventilação, poeira ou carga alta. Também copia um texto pronto para você pedir uma segunda opinião a uma IA."),
        ("Temperaturas na barra sem cobrir os ícones",
         "Com muitos programas abertos ou em telas menores, a faixa da barra de tarefas não fica mais por cima dos ícones. Ela encolhe para caber ao lado do relógio, passa para o lado esquerdo da barra se for preciso e, sem espaço nenhum, vira ícones perto do relógio até sobrar lugar de novo."),
        ("Configurações em telas menores",
         "O botão Salvar fica sempre à vista, e o conteúdo rola quando a janela não cabe na tela."),
    ], None),
    ("1.7.3", [
        ("Fechar ou deixar em segundo plano",
         "Ao clicar no X da janela, o ColdMonitor pergunta se continua em segundo plano, de olho nas "
         "temperaturas, ou se fecha de vez. Dá para lembrar a escolha e mudar depois em Configurações."),
        ("Aceite dos riscos dos testes",
         "Antes do primeiro teste de cada tipo, o botão Iniciar só libera depois de marcar que você leu e "
         "entendeu os riscos. O aceite fica salvo, mesmo depois de atualizar."),
    ], None),
    ("1.7.2", [
        ("Tour mais completo",
         "O tour agora tem um passo para a aba Upgrades e mostra as Configurações: onde ficam os números, "
         "quais métricas aparecem e como ajustar o overlay nos jogos."),
    ], ("Ver o tour", None)),
    ("1.7.0", [
        ("Nova aba Testes: estabilidade do PC",
         "Testes de processador, memória RAM e placa de vídeo, como os do OCCT. A peça fica em carga máxima e "
         "cada resultado é conferido: mostra se o PC aguenta overclock, undervolt, XMP/EXPO ou o calor sem "
         "errar nem travar."),
        ("Teste de jogo: tudo junto",
         "Processador, placa de vídeo e RAM trabalham ao mesmo tempo, como num jogo de verdade, com menu, "
         "carregamento e picos de carga. Pega o que os testes separados não pegam: a fonte no consumo máximo e "
         "o calor dentro do gabinete."),
        ("Placa de vídeo com DirectX 11",
         "O teste de placa de vídeo usa o DirectX 11 do Windows e passa para o OpenGL se precisar. Nada para "
         "instalar."),
        ("Segurança e log de erro",
         "Os testes param sozinhos se a peça esquentar demais, e cada um grava um log. Se o PC desligar no "
         "meio do teste, o ColdMonitor avisa na próxima vez que abrir e mostra o que aconteceu."),
        ("Tour pelo app",
         "Para rever o que cada parte do ColdMonitor faz: Configurações > Ver o tour."),
    ], ("Abrir a aba Testes", "Testes")),
]


def _num(v):
    try:
        return tuple(int(p) for p in str(v).split("."))
    except ValueError:
        return (0,)


def pendentes(vista, atual):
    """Entradas a mostrar para quem viu 'vista' por ultimo e abriu 'atual'.

    vista None: veio da 1.6.0 ou anterior (versoes sem este aviso), entao ve tudo depois dela."""
    vista = vista or "1.6.0"
    return [n for n in NOVIDADES if _num(vista) < _num(n[0]) <= _num(atual)]
