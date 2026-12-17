"""Comparação de digitais DO LADO DO SERVIDOR, para confirmar o recebimento
de EPI.

POR QUE NO SERVIDOR: a confirmação de entrega é prova de recebimento (NR-06).
Com PIN, quem confere é o servidor — o navegador manda os dígitos e o Flask
compara com o hash. Se a digital fosse conferida só na ponte local, o
servidor estaria aceitando a palavra do navegador ("pode confiar, bateu"), e
qualquer um com o console aberto confirmaria entrega no lugar de outra
pessoa. Então o navegador manda o TEMPLATE LIDO e a comparação acontece
aqui.

Este módulo NUNCA chama CIDBIO_Init: `CIDBIO_MatchTemplates` é algoritmo no
host e roda sem o aparelho — comprovado em 26/11/2026, score 20000 ao
comparar um template com ele mesmo, com o leitor livre. Inicializar aqui
tomaria a porta COM em modo exclusivo e brigaria com a ponte e com o ponto
da empresa, que dividem o mesmo leitor.

ATENÇÃO ao erro -8 ("IO on host"): ele aparece quando a porta do leitor está
tomada por OUTRO processo (foi o caso do IdBioTeste deixado aberto). Não
significa template inválido — por isso a mensagem de erro aqui fala em
leitor ocupado, e não em digital que não confere.
"""
import ctypes
import os
import threading
import time

# A escala do SDK vai de 0 a 20000. 12300 é o valor de referência que a ponte
# usa (ver ponte_biometria/leitor_controlid.LIMIAR_MATCH_SUGERIDO); os dois
# precisam andar juntos, senão a ponte identifica alguém que o servidor
# depois recusa na confirmação.
LIMIAR_PADRAO = 12300

CAMINHO_DLL = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "ponte_biometria", "sdk", "libcidbio.dll",
)

CIDBIO_ERROR_IO_ON_HOST = -8

# -11 NAO e falha de ambiente: e como este SDK responde "nao confere".
# Medido em 27/11/2026 com 6 digitais reais cadastradas: os 2 pares do MESMO
# dedo devolveram score (20000 e 17396) e TODOS os 13 pares de dedos
# diferentes devolveram -11, nenhum devolveu score baixo. Tratar isso como
# erro fazia a tela dizer "Falha ao comparar a digital (codigo -11)" quando
# a resposta certa era "a digital nao confere".
#
# Um template corrompido tambem pode cair aqui. Nos dois casos o lancamento
# e barrado, entao o efeito pratico e o mesmo; o que muda e a mensagem.
CIDBIO_ERROR_MATCHING = -11

# Quantas vezes insistir quando a porta do leitor esta ocupada, e quanto
# esperar entre uma tentativa e outra.
TENTATIVAS_PORTA_OCUPADA = 4
ESPERA_PORTA_OCUPADA_S = 0.5

_lock = threading.Lock()
_dll = None
_erro_carga = None


class VerificacaoIndisponivel(Exception):
    """Não dá pra comparar digital nesta instalação (DLL ausente, leitor
    ocupado por outro programa). Mensagem pronta pra mostrar na tela."""


def _carregar():
    global _dll, _erro_carga
    if _dll is not None or _erro_carga is not None:
        return
    if not os.path.exists(CAMINHO_DLL):
        _erro_carga = (
            f"A biblioteca de biometria não está nesta instalação ({CAMINHO_DLL})."
        )
        return
    try:
        dll = ctypes.CDLL(CAMINHO_DLL)
        dll.CIDBIO_MatchTemplates.restype = ctypes.c_int32
        dll.CIDBIO_MatchTemplates.argtypes = [
            ctypes.c_char_p, ctypes.c_char_p, ctypes.POINTER(ctypes.c_int32),
        ]
        dll.CIDBIO_Terminate.restype = ctypes.c_int32
        dll.CIDBIO_Terminate.argtypes = []
        _dll = dll
    except OSError as erro:
        _erro_carga = f"Não consegui carregar a biblioteca de biometria: {erro}"


def disponivel():
    """True se dá pra comparar digitais neste servidor."""
    with _lock:
        _carregar()
        return _dll is not None


def comparar(template_a, template_b):
    """Score 0..20000 entre dois templates base64. Levanta
    VerificacaoIndisponivel quando o problema é de ambiente (DLL, leitor
    ocupado) — nunca devolve 0 nesses casos, porque 0 significaria
    "digitais diferentes" e esconderia a falha real."""
    a = (template_a or "").encode("ascii", "ignore")
    b = (template_b or "").encode("ascii", "ignore")

    # Nova tentativa curta no -8. A BioUSB segura a porta do leitor durante a
    # janela de captura e a solta logo depois; como a conferencia acontece
    # imediatamente apos a leitura, dá pra chegar aqui com a porta ainda
    # ocupada por alguns instantes. Sem o retry isso viraria um erro
    # intermitente ("leitor ocupado") bem na hora de confirmar a entrega.
    for tentativa in range(TENTATIVAS_PORTA_OCUPADA):
        with _lock:
            _carregar()
            if _dll is None:
                raise VerificacaoIndisponivel(_erro_carga)
            score = ctypes.c_int32()
            try:
                ret = _dll.CIDBIO_MatchTemplates(a, b, ctypes.byref(score))
            finally:
                # DEVOLVE A PORTA. Medido em 26/11/2026: CIDBIO_MatchTemplates
                # ABRE o aparelho (a porta fica em ACCESS_DENIED pra todo mundo
                # depois da chamada) e so CIDBIO_Terminate a devolve. Sem isto,
                # a primeira conferencia de digital no servidor prendia o
                # leitor pelo resto da vida do processo Flask -- e era isso que
                # deixava a ponte e a BioUSB sem aparelho, com a tela acusando
                # "leitor ocupado por outro programa".
                _dll.CIDBIO_Terminate()
        if ret != CIDBIO_ERROR_IO_ON_HOST:
            break
        if tentativa < TENTATIVAS_PORTA_OCUPADA - 1:
            time.sleep(ESPERA_PORTA_OCUPADA_S)

    if ret == CIDBIO_ERROR_MATCHING:
        return 0  # nao confere
    if ret == CIDBIO_ERROR_IO_ON_HOST:
        raise VerificacaoIndisponivel(
            "O leitor de digital está ocupado por outro programa neste computador "
            "(o IdBioTeste aberto é a causa mais comum). Feche-o e tente de novo."
        )
    if ret < 0:
        raise VerificacaoIndisponivel(
            f"Falha ao comparar a digital (código {ret})."
        )
    return score.value


def confere(template_lido, template_cadastrado, limiar=LIMIAR_PADRAO):
    """(bateu, score). Quem chama decide o que fazer com o score — ele é
    gravado junto com a entrega mesmo quando não bate, porque é esse número
    que permite calibrar o limiar depois."""
    score = comparar(template_lido, template_cadastrado)
    return score >= limiar, score
