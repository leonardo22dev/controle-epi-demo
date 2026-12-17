import math
from datetime import datetime, timedelta

from flask import Blueprint, render_template, request
from flask_login import current_user, login_required

from ..constants import NAV_ITEMS, PLANTAS
from ..db import get_db
from ..utils import data_hoje_br, parse_data_br

bp = Blueprint("core", __name__)

LIMITE_ESTOQUE_BAIXO = 5
LIMITE_TOP_GRAFICO = 8
ALVO_TICKS_EIXO = 4


def _eixo_bonito(maior_valor, alvo_ticks=ALVO_TICKS_EIXO):
    """Gera marcações "redondas" pro eixo (0, 5, 10, 15, 20 em vez de tentar
    caber exatamente no maior valor) — mesmo truque de qualquer lib de
    gráfico de verdade, pra ficar com cara de eixo e não de barra crua."""
    if maior_valor <= 0:
        return {"topo": 1, "ticks": [0, 1]}
    passo_bruto = maior_valor / alvo_ticks
    expoente = math.floor(math.log10(passo_bruto))
    base = 10 ** expoente
    passo = base * 10
    for candidato in (1, 2, 2.5, 5, 10):
        if candidato * base >= passo_bruto - 1e-9:
            passo = candidato * base
            break
    topo = math.ceil(maior_valor / passo) * passo
    n = int(round(topo / passo))
    ticks = []
    for i in range(n + 1):
        valor = passo * i
        ticks.append(int(round(valor)) if float(valor).is_integer() else round(valor, 1))
    return {"topo": topo, "ticks": ticks}


def _plantas_do_kpi(modulo, planta_selecionada):
    """Plantas a considerar num KPI: interseção entre a planta escolhida no
    filtro (ou todas, se "TODAS") e as plantas em que o usuário tem "ver"
    NAQUELE módulo especificamente — dois usuários podem estar na mesma
    planta mas com módulos liberados diferentes."""
    permitidas = current_user.plantas_atribuidas(modulo, "ver")
    if planta_selecionada != "TODAS":
        return [planta_selecionada] if planta_selecionada in permitidas else []
    return permitidas


def _in_clause(coluna, valores):
    if not valores:
        return "0", []
    return f"{coluna} IN ({','.join('?' for _ in valores)})", list(valores)


def _grafico_barras(pares):
    """`pares`: [(rótulo, valor), ...] em qualquer ordem. Devolve os top N já
    ordenados desc, cada um com o percentual da barra relativo ao TOPO do
    eixo (não ao maior valor — por isso a maior barra não bate exatamente na
    ponta, igual um eixo de verdade), mais as marcações do eixo pro template
    desenhar a grade."""
    pares = sorted(((r, v) for r, v in pares if v), key=lambda item: item[1], reverse=True)
    top = pares[:LIMITE_TOP_GRAFICO]
    maior = top[0][1] if top else 0
    eixo = _eixo_bonito(maior)
    topo = eixo["topo"] or 1
    return {
        "itens": [
            {"rotulo": rotulo, "valor": valor, "percentual": round(100 * valor / topo, 1)}
            for rotulo, valor in top
        ],
        "tem_mais": len(pares) > LIMITE_TOP_GRAFICO,
        "eixo": [{"valor": t, "percentual": round(100 * t / topo, 1)} for t in eixo["ticks"]],
    }


def _consumo_por_setor(db, clausula, params):
    linhas = db.execute(
        f"SELECT COALESCE(NULLIF(TRIM(setor), ''), 'Sem setor'), SUM(qtd_entregue) "
        f"FROM entregas WHERE {clausula} GROUP BY 1",
        params,
    ).fetchall()
    return _grafico_barras([(r[0], r[1]) for r in linhas])


def _consumo_por_epi(db, clausula, params):
    linhas = db.execute(
        f"SELECT epi_nome, tamanho, SUM(qtd_entregue) FROM entregas WHERE {clausula} GROUP BY epi_nome, tamanho",
        params,
    ).fetchall()
    pares = [(f"{nome} - Tam {tamanho}" if tamanho else nome, total) for nome, tamanho, total in linhas]
    return _grafico_barras(pares)


def _calcular_kpis(db, planta_selecionada):
    kpis = {}

    if current_user.tem_permissao("FUNCIONÁRIOS", "ver"):
        kpis["funcionarios"] = db.execute("SELECT COUNT(*) FROM funcionarios WHERE ativo = 1").fetchone()[0]

    plantas_estoque = _plantas_do_kpi("ESTOQUE", planta_selecionada)
    if current_user.tem_permissao("ESTOQUE", "ver"):
        clausula, params = _in_clause("planta", plantas_estoque)
        kpis["epis_cadastrados"] = db.execute(f"SELECT COUNT(*) FROM epis WHERE {clausula}", params).fetchone()[0]
        kpis["estoque_baixo"] = db.execute(
            f"SELECT COUNT(*) FROM epis WHERE {clausula} AND estoque <= ?", params + [LIMITE_ESTOQUE_BAIXO]
        ).fetchone()[0]

    graficos = {}
    if current_user.tem_permissao("LANÇAMENTO", "ver") or current_user.tem_permissao("HISTÓRICO", "ver"):
        modulo = "LANÇAMENTO" if current_user.tem_permissao("LANÇAMENTO", "ver") else "HISTÓRICO"
        plantas_entregas = _plantas_do_kpi(modulo, planta_selecionada)
        clausula, params = _in_clause("planta", plantas_entregas)
        kpis["entregas_hoje"] = db.execute(
            f"SELECT COUNT(*) FROM entregas WHERE {clausula} AND data = ?", params + [data_hoje_br()]
        ).fetchone()[0]
        graficos["consumo_setor"] = _consumo_por_setor(db, clausula, params)
        graficos["consumo_epi"] = _consumo_por_epi(db, clausula, params)

    plantas_trocas = _plantas_do_kpi("TROCAS", planta_selecionada)
    if current_user.tem_permissao("TROCAS", "ver"):
        vencidos, atencao = 0, 0
        if plantas_trocas:
            clausula, params = _in_clause("e.planta", plantas_trocas)
            query = f'''SELECT MAX(e.data), ep.validade_meses
                       FROM entregas e
                       JOIN epis ep ON e.epi_nome = ep.nome AND e.planta = ep.planta
                       LEFT JOIN funcionarios f ON f.nome = e.funcionario
                       WHERE ep.validade_meses > 0 AND (f.ativo IS NULL OR f.ativo = 1) AND {clausula}
                       GROUP BY e.funcionario, e.epi_nome, e.planta'''
            hoje = datetime.now()
            for data_str, dias_validade in db.execute(query, params):
                dt_ult = parse_data_br(data_str)
                if dt_ult is None:
                    continue
                dias_falta = (dt_ult + timedelta(days=int(dias_validade)) - hoje).days
                if dias_falta <= 0:
                    vencidos += 1
                elif dias_falta <= 15:
                    atencao += 1
        kpis["trocas_vencidas"] = vencidos
        kpis["trocas_atencao"] = atencao

    return kpis, graficos


@bp.route("/")
@login_required
def index():
    db = get_db()
    plantas_visiveis = current_user.plantas_atribuidas() if not current_user.is_admin else PLANTAS
    planta_selecionada = request.args.get("planta") or "TODAS"
    if planta_selecionada != "TODAS" and planta_selecionada not in plantas_visiveis:
        planta_selecionada = "TODAS"

    modulos_visiveis = [item for item in NAV_ITEMS if current_user.tem_permissao(item[0], "ver")]
    kpis, graficos = _calcular_kpis(db, planta_selecionada)

    return render_template(
        "core/index.html",
        modulos_visiveis=modulos_visiveis,
        kpis=kpis,
        graficos=graficos,
        plantas_visiveis=plantas_visiveis,
        planta_selecionada=planta_selecionada,
    )
