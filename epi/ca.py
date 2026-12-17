"""Situação do Certificado de Aprovação (CA) de um EPI.

POR QUE ISSO BLOQUEIA A ENTREGA: um EPI com CA vencido não é EPI válido
perante a NR-06. Entregar assim e ainda registrar numa ficha assinada
produz prova documentada contra a empresa — numa fiscalização ou num
acidente, aquele papel trabalha contra quem o emitiu. Por isso o lançamento
é barrado, no mesmo espírito da confirmação de recebimento: o que não pode
acontecer, não acontece, em vez de acontecer com um aviso.

CUIDADO COM O "SEM DATA": a maioria dos EPIs cadastrados ainda não tem
vencimento preenchido. Sem data NÃO é vencido — é desconhecido, e tratar
desconhecido como vencido pararia o almoxarifado inteiro de uma vez. A tela
de Estoque mostra quantos estão assim, porque uma proteção que depende de
um campo vazio precisa dizer onde ela não está protegendo nada.
"""
from datetime import date

from .utils import parse_data_br

# Com quantos dias de antecedência o sistema começa a avisar. Trocar o CA
# envolve comprar lote novo e atualizar cadastro, então avisar em cima da
# hora não ajuda ninguém.
DIAS_AVISO_PADRAO = 30

VENCIDO = "vencido"
VENCE_EM_BREVE = "vence_em_breve"
OK = "ok"
SEM_DATA = "sem_data"


def situacao(vencimento_br, hoje=None, dias_aviso=DIAS_AVISO_PADRAO):
    """(situação, dias) para um vencimento em dd/mm/aaaa.

    `dias` é quanto falta (negativo quando já venceu), ou None sem data.
    Data em formato inesperado vira SEM_DATA, não VENCIDO: um cadastro
    digitado errado não pode bloquear a entrega de um EPI que pode estar
    perfeitamente válido.
    """
    if not (vencimento_br or "").strip():
        return SEM_DATA, None
    data = parse_data_br(vencimento_br)
    if data is None:
        return SEM_DATA, None

    hoje = hoje or date.today()
    dias = (data.date() - hoje).days
    if dias < 0:
        return VENCIDO, dias
    if dias <= dias_aviso:
        return VENCE_EM_BREVE, dias
    return OK, dias


def rotulo(situacao_ca, dias):
    """Texto curto pra tela."""
    if situacao_ca == VENCIDO:
        return f"CA vencido há {abs(dias)} dia{'s' if abs(dias) != 1 else ''}"
    if situacao_ca == VENCE_EM_BREVE:
        if dias == 0:
            return "CA vence hoje"
        return f"CA vence em {dias} dia{'s' if dias != 1 else ''}"
    if situacao_ca == SEM_DATA:
        return "sem data de CA"
    return "CA válido"


def impede_entrega(vencimento_br, hoje=None):
    """(impede, motivo). Só o CA VENCIDO impede."""
    estado, dias = situacao(vencimento_br, hoje)
    if estado == VENCIDO:
        return True, rotulo(estado, dias)
    return False, None
