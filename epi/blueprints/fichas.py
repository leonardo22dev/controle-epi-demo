"""Módulo Fichas EPI — geração da Ficha de Controle e Recibo de Entrega de EPI
(NR-06), em PDF, pra assinatura do funcionário. Porte de setup_fichas /
atualizar_combo_ficha_func / _buscar_dados_funcionario / _buscar_entregas /
gerar_ficha_individual / gerar_fichas_lote do sistema desktop (sistema_epi.py).

A montagem do PDF em si mora em epi/pdf.py (gerar_pdf_ficha) — aqui só busca
os dados no banco (mesmas queries do desktop) e trata os dois fluxos: uma
ficha (devolvida direto como download) ou o lote de todos os funcionários com
entrega registrada (devolvido como .zip, no lugar do os.startfile do desktop
que abria a pasta no explorador — sem equivalente em navegador).
"""
import os
import zipfile
from datetime import datetime

from flask import Blueprint, current_app, flash, redirect, render_template, request, send_file, url_for
from flask_login import current_user

from ..decorators import checar_permissao_planta, requer_permissao
from ..db import get_db
from ..pdf import gerar_pdf_ficha
from ..utils import data_iso_para_br, parse_data_br

bp = Blueprint("fichas", __name__)


def _pasta_fichas_raiz():
    """Pasta 'fichas/' na raiz do projeto (irmã do gestao_epi.db), resolvida
    a partir de current_app.root_path — NUNCA um caminho relativo puro: o
    Flask resolve send_file(caminho_relativo) contra app.root_path (que aponta
    pra dentro do pacote epi/), enquanto os.makedirs/open resolveriam contra o
    cwd do processo. Os dois caminhos relativos "iguais" apontavam pra pastas
    diferentes na prática — por isso o download sempre dava 404."""
    return os.path.join(os.path.dirname(current_app.root_path), "fichas")


def _sanitizar_nome_arquivo(nome):
    """Mesma sanitização do desktop: só alfanumérico/espaço, espaço vira "_"."""
    return "".join(c for c in nome if c.isalnum() or c == " ").strip().replace(" ", "_")


def _buscar_dados_funcionario(db, nome):
    return db.execute(
        "SELECT id, nome, funcao, setor, data_admissao FROM funcionarios WHERE nome = ?", (nome,)
    ).fetchone()


def _buscar_assinatura(db, funcionario_id):
    linha = db.execute("SELECT imagem FROM assinaturas WHERE funcionario_id = ?", (funcionario_id,)).fetchone()
    return linha["imagem"] if linha else None


def _buscar_entregas(db, nome, data_ini=None, data_fim=None, planta=None, plantas_permitidas=None):
    """`plantas_permitidas`: None = sem restrição (admin); lista = restringe às
    plantas do usuário mesmo quando planta="TODAS (GERAL)" (impede um usuário
    vinculado só à Matriz de gerar ficha com entregas de uma Filial)."""
    q = (
        "SELECT data, epi_nome, ca, qtd_entregue, tamanho, planta, "
        "confirmado_por, lancado_por, lancado_em FROM entregas WHERE funcionario = ?"
    )
    params = [nome]
    if planta and planta != "TODAS (GERAL)":
        q += " AND planta = ?"
        params.append(planta)
    elif plantas_permitidas is not None:
        if not plantas_permitidas:
            q += " AND 0"
        else:
            placeholders = ",".join("?" for _ in plantas_permitidas)
            q += f" AND planta IN ({placeholders})"
            params.extend(plantas_permitidas)
    rows = db.execute(q + " ORDER BY id", params).fetchall()

    if not data_ini and not data_fim:
        return rows

    dt_ini = parse_data_br(data_ini) if data_ini else None
    dt_fim = parse_data_br(data_fim) if data_fim else None

    def dentro_periodo(data_str):
        dt = parse_data_br(data_str)
        if dt is None:
            return True  # data em formato inesperado: não descarta o registro (igual ao desktop)
        if dt_ini and dt < dt_ini:
            return False
        if dt_fim and dt > dt_fim:
            return False
        return True

    return [r for r in rows if dentro_periodo(r["data"])]


def _periodo_txt(data_ini, data_fim, planta_sel):
    periodo_txt = f"{data_ini or 'início'} até {data_fim or 'hoje'}" if (data_ini or data_fim) else ""
    if planta_sel != "TODAS (GERAL)":
        periodo_txt = (periodo_txt + f" | Planta: {planta_sel}") if periodo_txt else f"Planta: {planta_sel}"
    return periodo_txt


def _ler_filtros_form():
    """Lê funcionário/período/planta do POST. As datas chegam como
    <input type=date> (ISO) e são convertidas de volta pro formato dd/mm/aaaa
    usado nas comparações e no banco."""
    nome = (request.form.get("funcionario") or "").strip()
    data_ini = data_iso_para_br(request.form.get("data_ini") or "")
    data_fim = data_iso_para_br(request.form.get("data_fim") or "")
    planta_sel = request.form.get("planta") or "TODAS (GERAL)"
    return nome, data_ini, data_fim, planta_sel


def _plantas_permitidas_para_query():
    """None pro admin (sem restrição); lista de plantas pro usuário comum."""
    return None if current_user.is_admin else current_user.plantas_atribuidas("FICHAS EPI", "ver")


@bp.route("/")
@requer_permissao("FICHAS EPI", "ver")
def index():
    db = get_db()
    nomes = [r[0] for r in db.execute("SELECT nome FROM funcionarios ORDER BY nome")]
    plantas = current_user.plantas_atribuidas("FICHAS EPI", "ver")

    # Vínculos de cada funcionário (histórico de admissão/desligamento) —
    # usado no formulário pra, ao escolher a pessoa, oferecer "qual período"
    # gerar a ficha, sem precisar digitar as datas de cabeça (importante
    # pra quem foi desligado e readmitido: cada passagem é um período aqui).
    linhas_vinculos = db.execute(
        "SELECT f.nome, v.data_admissao, v.data_desligamento FROM vinculos v "
        "JOIN funcionarios f ON f.id = v.funcionario_id"
    ).fetchall()
    vinculos_por_nome = {}
    for linha in linhas_vinculos:
        vinculos_por_nome.setdefault(linha["nome"], []).append(
            {"data_admissao": linha["data_admissao"], "data_desligamento": linha["data_desligamento"]}
        )
    # Ordena cada lista por data real — "ORDER BY data_admissao" no SQL
    # compararia como texto dd/mm/aaaa (lexicográfico), que não é
    # cronológico (ex.: "05/10/2026" viria antes de "24/08/2026" como texto).
    for vinculos in vinculos_por_nome.values():
        vinculos.sort(key=lambda v: parse_data_br(v["data_admissao"]) or datetime.min)

    return render_template(
        "fichas/index.html", nomes=nomes, plantas=plantas, vinculos_por_nome=vinculos_por_nome
    )


@bp.route("/individual", methods=["POST"])
@requer_permissao("FICHAS EPI", "editar")
def individual():
    db = get_db()
    nome, data_ini, data_fim, planta_sel = _ler_filtros_form()
    if planta_sel != "TODAS (GERAL)":
        checar_permissao_planta(planta_sel, "FICHAS EPI", "editar")

    if not nome:
        flash("Selecione uma pessoa.", "erro")
        return redirect(url_for("fichas.index"))

    dados = _buscar_dados_funcionario(db, nome)
    if not dados:
        flash(f"Pessoa '{nome}' não encontrada no cadastro.", "erro")
        return redirect(url_for("fichas.index"))

    funcao, setor, data_admissao = dados["funcao"], dados["setor"], dados["data_admissao"]
    entregas = _buscar_entregas(
        db, nome, data_ini or None, data_fim or None, planta_sel,
        plantas_permitidas=_plantas_permitidas_para_query(),
    )
    periodo_txt = _periodo_txt(data_ini, data_fim, planta_sel)
    assinatura = _buscar_assinatura(db, dados["id"])

    pasta_fichas = _pasta_fichas_raiz()
    os.makedirs(pasta_fichas, exist_ok=True)
    nome_arquivo = _sanitizar_nome_arquivo(nome)
    caminho = os.path.join(pasta_fichas, f"Ficha_{nome_arquivo}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf")

    try:
        gerar_pdf_ficha(nome, funcao, setor, data_admissao, entregas, caminho, periodo_txt, assinatura_funcionario=assinatura)
    except Exception as e:
        flash(f"Erro ao gerar PDF: {e}", "erro")
        return redirect(url_for("fichas.index"))

    return send_file(caminho, as_attachment=True)


@bp.route("/lote", methods=["POST"])
@requer_permissao("FICHAS EPI", "editar")
def lote():
    db = get_db()
    _, data_ini, data_fim, planta_sel = _ler_filtros_form()
    if planta_sel != "TODAS (GERAL)":
        checar_permissao_planta(planta_sel, "FICHAS EPI", "editar")
    plantas_permitidas = _plantas_permitidas_para_query()

    nomes = [r[0] for r in db.execute("SELECT DISTINCT funcionario FROM entregas ORDER BY funcionario")]
    if not nomes:
        flash("Nenhuma entrega registrada ainda.", "erro")
        return redirect(url_for("fichas.index"))

    periodo_txt = _periodo_txt(data_ini, data_fim, planta_sel)

    pasta = os.path.join(_pasta_fichas_raiz(), f"lote_{datetime.now().strftime('%Y%m%d_%H%M%S')}")
    os.makedirs(pasta, exist_ok=True)

    geradas, erros = 0, 0
    for nome in nomes:
        dados = _buscar_dados_funcionario(db, nome)
        if dados:
            funcao, setor, data_admissao = dados["funcao"], dados["setor"], dados["data_admissao"]
            assinatura = _buscar_assinatura(db, dados["id"])
        else:
            funcao, setor, data_admissao, assinatura = "-", "-", None, None
        entregas = _buscar_entregas(
            db, nome, data_ini or None, data_fim or None, planta_sel,
            plantas_permitidas=plantas_permitidas,
        )
        if not entregas:
            continue
        nome_arquivo = _sanitizar_nome_arquivo(nome)
        caminho = os.path.join(pasta, f"Ficha_{nome_arquivo}.pdf")
        try:
            gerar_pdf_ficha(nome, funcao, setor, data_admissao, entregas, caminho, periodo_txt, assinatura_funcionario=assinatura)
            geradas += 1
        except Exception as e:
            erros += 1
            current_app.logger.warning("Falha ao gerar ficha em lote para %s: %s", nome, e)

    if geradas == 0:
        flash("Nenhuma entrega encontrada para os filtros informados.", "erro")
        return redirect(url_for("fichas.index"))

    caminho_zip = f"{pasta}.zip"
    with zipfile.ZipFile(caminho_zip, "w", zipfile.ZIP_DEFLATED) as zf:
        for arquivo in os.listdir(pasta):
            zf.write(os.path.join(pasta, arquivo), arcname=arquivo)

    if erros:
        flash(f"Lote concluído com {geradas} ficha(s) geradas e {erros} erro(s) — veja o log do servidor.", "erro")

    return send_file(caminho_zip, as_attachment=True, download_name=os.path.basename(caminho_zip))
