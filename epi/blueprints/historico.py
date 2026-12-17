from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user

from ..decorators import checar_permissao_planta, requer_permissao
from ..db import get_db
from ..utils import data_br_para_iso, data_iso_para_br

bp = Blueprint("historico", __name__)


@bp.route("/")
@requer_permissao("HISTÓRICO", "ver")
def index():
    db = get_db()
    plantas_permitidas = current_user.plantas_atribuidas("HISTÓRICO", "ver")

    nome = (request.args.get("nome") or "").strip()
    epi = (request.args.get("epi") or "").strip()
    setor = (request.args.get("setor") or "").strip()
    data_filtro_iso = request.args.get("data") or ""
    planta = request.args.get("planta") or "TODAS"

    data_filtro_br = data_iso_para_br(data_filtro_iso)

    query = (
        "SELECT id, data, funcionario, setor, epi_nome, ca, qtd_entregue, tamanho, planta, "
        "confirmado_por, lancado_por, lancado_em FROM entregas WHERE 1=1"
    )
    params = []
    if nome:
        query += " AND funcionario LIKE ?"
        params.append(f"%{nome}%")
    if epi:
        query += " AND epi_nome LIKE ?"
        params.append(f"%{epi}%")
    if setor:
        query += " AND setor LIKE ?"
        params.append(f"%{setor}%")
    if data_filtro_br:
        query += " AND data = ?"
        params.append(data_filtro_br)

    if planta != "TODAS":
        checar_permissao_planta(planta, "HISTÓRICO", "ver")
        query += " AND planta = ?"
        params.append(planta)
    elif not current_user.is_admin:
        # "TODAS" pra um usuário não-admin significa "todas as plantas DELE",
        # nunca a empresa inteira — sem isso, um usuário vinculado só à Matriz
        # conseguiria ver o histórico das Filiais escolhendo "TODAS".
        if not plantas_permitidas:
            query += " AND 0"
        else:
            placeholders = ",".join("?" for _ in plantas_permitidas)
            query += f" AND planta IN ({placeholders})"
            params.extend(plantas_permitidas)

    lancamentos = db.execute(query + " ORDER BY id DESC", params).fetchall()

    filtros = {"nome": nome, "epi": epi, "setor": setor, "data": data_filtro_iso, "planta": planta}
    return render_template(
        "historico/index.html", lancamentos=lancamentos, plantas=plantas_permitidas, filtros=filtros
    )


@bp.route("/<int:id>/editar", methods=["GET", "POST"])
@requer_permissao("HISTÓRICO", "editar")
def editar(id):
    db = get_db()
    lancamento = db.execute(
        "SELECT id, data, funcionario, setor, epi_nome, ca, qtd_entregue, tamanho, planta "
        "FROM entregas WHERE id=?",
        (id,),
    ).fetchone()
    if lancamento is None:
        flash("Lançamento não encontrado.", "erro")
        return redirect(url_for("historico.index"))
    checar_permissao_planta(lancamento["planta"], "HISTÓRICO", "editar")

    if request.method == "POST":
        data_informada = data_iso_para_br(request.form.get("data"))
        # Mantém a data atual se o campo vier vazio/inválido, em vez de gravar em branco.
        data_nova = data_informada or lancamento["data"]
        funcionario = (request.form.get("funcionario") or "").strip().upper()
        setor = (request.form.get("setor") or "").strip().upper()

        try:
            nova_qtd = int(request.form.get("quantidade"))
        except (TypeError, ValueError):
            flash("Verifique se a quantidade é um número inteiro.", "erro")
            return redirect(url_for("historico.editar", id=id))

        dif = nova_qtd - lancamento["qtd_entregue"]

        # Correção de bug do sistema desktop: o UPDATE original não filtrava por
        # tamanho, então podia ajustar o saldo do tamanho errado quando o mesmo
        # nome de EPI tem várias linhas (uma por tamanho) na mesma planta.
        db.execute(
            "UPDATE epis SET estoque = estoque - ? WHERE nome=? AND planta=? "
            "AND (tamanho = ? OR (tamanho IS NULL AND ? IS NULL))",
            (dif, lancamento["epi_nome"], lancamento["planta"], lancamento["tamanho"], lancamento["tamanho"]),
        )
        db.execute(
            "UPDATE entregas SET data=?, funcionario=?, setor=?, qtd_entregue=? WHERE id=?",
            (data_nova, funcionario, setor, nova_qtd, id),
        )
        db.commit()
        flash("Lançamento atualizado!", "sucesso")
        return redirect(url_for("historico.index"))

    data_valor_iso = data_br_para_iso(lancamento["data"])
    return render_template("historico/editar.html", lancamento=lancamento, data_valor_iso=data_valor_iso)


@bp.route("/<int:id>/excluir", methods=["POST"])
@requer_permissao("HISTÓRICO", "excluir")
def excluir(id):
    db = get_db()
    lancamento = db.execute(
        "SELECT id, epi_nome, planta, tamanho, qtd_entregue FROM entregas WHERE id=?", (id,)
    ).fetchone()
    if lancamento is None:
        flash("Lançamento não encontrado.", "erro")
        return redirect(url_for("historico.index"))
    checar_permissao_planta(lancamento["planta"], "HISTÓRICO", "excluir")

    # Mesma correção de bug do filtro por tamanho aplicada na edição.
    db.execute(
        "UPDATE epis SET estoque = estoque + ? WHERE nome=? AND planta=? "
        "AND (tamanho = ? OR (tamanho IS NULL AND ? IS NULL))",
        (lancamento["qtd_entregue"], lancamento["epi_nome"], lancamento["planta"], lancamento["tamanho"], lancamento["tamanho"]),
    )
    db.execute("DELETE FROM entregas WHERE id=?", (id,))
    db.commit()
    flash("Lançamento excluído e estoque devolvido.", "sucesso")
    return redirect(url_for("historico.index"))
