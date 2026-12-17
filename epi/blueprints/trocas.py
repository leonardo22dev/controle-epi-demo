"""Módulo TROCAS — somente leitura. Mostra, por funcionário/EPI, a última
entrega e se o EPI está vencido ou perto de vencer, a partir da validade (em
dias, apesar do nome da coluna "validade_meses" no banco) cadastrada no EPI.
Porte fiel de setup_trocas/atualizar_lista_trocas do sistema desktop
(sistema_epi.py linhas 583-625) — sem edição/exclusão, só filtro + listagem.
"""
from datetime import datetime, timedelta

from flask import Blueprint, render_template, request
from flask_login import current_user

from ..decorators import checar_permissao_planta, requer_permissao
from ..db import get_db
from ..exportacao import gerar_download_excel
from ..utils import parse_data_br

bp = Blueprint("trocas", __name__)


def _ler_filtros():
    return (
        (request.args.get("nome") or "").strip(),
        (request.args.get("epi") or "").strip(),
        request.args.get("planta") or "TODAS",
    )


# Duas fontes pra "última entrega": o que foi lançado no sistema e o que veio
# da planilha de controle da planta (tabela trocas_importadas — ver db.py).
# A planilha não vira entrega, justamente pra não entrar na ficha nem mexer em
# estoque; o encontro das duas acontece aqui, só pro cálculo do vencimento.
FONTES_ULTIMA_ENTREGA = '''
    SELECT funcionario, epi_nome, data, planta, 'sistema' AS origem FROM entregas
    UNION ALL
    SELECT funcionario, epi_nome, data, planta, 'planilha' AS origem FROM trocas_importadas
'''


def _buscar_linhas(plantas_permitidas, filtro_nome, filtro_epi, filtro_planta):
    """Checa a permissão da planta filtrada e devolve as linhas já
    calculadas (vencido/atenção/ok) — reaproveitado pela tela e pela
    exportação em Excel, sempre com os mesmos filtros."""
    # LEFT JOIN com funcionarios só pra filtrar quem foi desligado (não faz
    # sentido alertar sobre troca de EPI de alguém que não trabalha mais
    # aqui); IS NULL cobre o caso defensivo de não achar o funcionário.
    query = f'''SELECT b.funcionario, b.epi_nome, b.data, b.origem, ep.validade_meses, b.planta
               FROM ({FONTES_ULTIMA_ENTREGA}) b
               JOIN epis ep ON b.epi_nome = ep.nome AND b.planta = ep.planta
               LEFT JOIN funcionarios f ON f.nome = b.funcionario
               WHERE ep.validade_meses > 0 AND (f.ativo IS NULL OR f.ativo = 1)'''
    params = []
    if filtro_planta != "TODAS":
        checar_permissao_planta(filtro_planta, "TROCAS", "ver")
        query += " AND b.planta = ?"
        params.append(filtro_planta)
    elif not current_user.is_admin:
        # mesma regra do Histórico: "TODAS" pra um usuário comum é só "todas as
        # plantas dele", nunca a empresa inteira.
        if not plantas_permitidas:
            query += " AND 0"
        else:
            placeholders = ",".join("?" for _ in plantas_permitidas)
            query += f" AND b.planta IN ({placeholders})"
            params.extend(plantas_permitidas)
    if filtro_nome:
        query += " AND b.funcionario LIKE ?"
        params.append(f"%{filtro_nome}%")
    if filtro_epi:
        query += " AND b.epi_nome LIKE ?"
        params.append(f"%{filtro_epi}%")

    # A última entrega é escolhida aqui, e não com MAX() no SQL: "data" é
    # texto no formato dd/mm/aaaa, e MAX() nesse formato compara o DIA
    # primeiro — "31/01/2020" sai na frente de "01/12/2026". Com a planilha
    # entrando na conta, essa inversão passaria a valer pra base inteira.
    db = get_db()
    hoje = datetime.now()
    ultimas = {}
    for func, epi_nome, data_str, origem, dias_validade, planta_linha in db.execute(query, params):
        dt_ult = parse_data_br(data_str)
        if dt_ult is None:
            continue  # mesma regra do desktop: ignora linha com data ilegível
        chave = (func, epi_nome, planta_linha)
        anterior = ultimas.get(chave)
        if anterior is None or dt_ult > anterior[0]:
            ultimas[chave] = (dt_ult, data_str, origem, dias_validade)

    linhas = []
    for (func, epi_nome, planta_linha), (dt_ult, data_str, origem, dias_validade) in ultimas.items():
        dt_venc = dt_ult + timedelta(days=int(dias_validade))
        dias_falta = (dt_venc - hoje).days
        if dias_falta <= 0:
            status, badge = "VENCIDO", "badge-urgente"
        elif dias_falta <= 15:
            status, badge = "ATENÇÃO", "badge-atencao"
        else:
            status, badge = "OK", "badge-ok"
        linhas.append({
            "funcionario": func,
            "epi": epi_nome,
            "ultima_entrega": data_str,
            "vencimento": dt_venc.strftime("%d/%m/%Y"),
            "restante": f"{dias_falta} dias",
            "status": status,
            "badge": badge,
            "planta": planta_linha,
            "origem": "Planilha" if origem == "planilha" else "Sistema",
        })
    linhas.sort(key=lambda linha: (linha["funcionario"], linha["epi"]))
    return linhas


@bp.route("/")
@requer_permissao("TROCAS", "ver")
def index():
    plantas_permitidas = current_user.plantas_atribuidas("TROCAS", "ver")
    filtro_nome, filtro_epi, filtro_planta = _ler_filtros()
    linhas = _buscar_linhas(plantas_permitidas, filtro_nome, filtro_epi, filtro_planta)

    return render_template(
        "trocas/index.html",
        linhas=linhas,
        plantas=plantas_permitidas,
        filtro_nome=filtro_nome,
        filtro_epi=filtro_epi,
        filtro_planta=filtro_planta,
    )


@bp.route("/exportar")
@requer_permissao("TROCAS", "ver")
def exportar():
    plantas_permitidas = current_user.plantas_atribuidas("TROCAS", "ver")
    filtro_nome, filtro_epi, filtro_planta = _ler_filtros()
    linhas = _buscar_linhas(plantas_permitidas, filtro_nome, filtro_epi, filtro_planta)

    colunas = [
        ("funcionario", "Pessoa"), ("epi", "EPI"), ("ultima_entrega", "Última entrega"),
        ("origem", "Origem da data"), ("vencimento", "Vencimento"), ("restante", "Restante"),
        ("status", "Status"), ("planta", "Planta"),
    ]
    return gerar_download_excel(linhas, colunas, "Trocas", "trocas.xlsx")
