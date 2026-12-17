"""Helpers de data compartilhados pelos módulos de negócio. A lógica de
negócio portada do sistema desktop continua guardando/comparando datas como
texto "dd/mm/aaaa" (mesmo formato do banco real) — esses helpers só convertem
na borda, entre o <input type="date"> (ISO, melhor UX web) e esse formato."""
from datetime import datetime


def data_hoje_br():
    return datetime.now().strftime("%d/%m/%Y")


def data_iso_para_br(data_iso):
    """'aaaa-mm-dd' -> 'dd/mm/aaaa'. Retorna '' se vazio/inválido."""
    if not data_iso:
        return ""
    try:
        return datetime.strptime(data_iso, "%Y-%m-%d").strftime("%d/%m/%Y")
    except ValueError:
        return ""


def data_br_para_iso(data_br):
    """'dd/mm/aaaa' -> 'aaaa-mm-dd', para preencher o value= de <input type=date>
    ao reabrir um formulário de edição. Retorna '' se vazio/inválido."""
    if not data_br:
        return ""
    try:
        return datetime.strptime(data_br, "%d/%m/%Y").strftime("%Y-%m-%d")
    except ValueError:
        return ""


def parse_data_br(data_str):
    """'dd/mm/aaaa' -> datetime, ou None se vazio/inválido."""
    if not data_str:
        return None
    try:
        return datetime.strptime(data_str, "%d/%m/%Y")
    except ValueError:
        return None


def carimbo_enxuto(lancado_em, data_entrega):
    """Carimbo de lançamento sem repetir a data que já está na linha.

    A entrega é quase sempre lançada no mesmo dia em que acontece, então
    mostrar "16/11/2026" na coluna da entrega e "16/11/2026 09:29" na coluna
    do lançamento repetia a data duas vezes na mesma linha, sem acrescentar
    nada. Mesmo dia -> só a hora. Dias diferentes -> data e hora inteiras,
    porque aí a divergência é justamente a informação que interessa numa
    auditoria (lançamento feito depois, ou entrega retroagida).
    """
    carimbo = (lancado_em or "").strip()
    if not carimbo:
        return ""
    prefixo = f"{data_entrega} " if data_entrega else None
    if prefixo and carimbo.startswith(prefixo):
        return carimbo[len(prefixo):]
    return carimbo
