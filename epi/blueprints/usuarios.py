"""Módulo USUÁRIOS (admin-only): quem acessa o sistema, em quais plantas, e o
que cada um pode ver/editar/excluir por módulo — por planta pros módulos
ligados a planta, e uma permissão única global pra Funcionários. Porta
setup_usuarios/atualizar_lista_usuarios/_grade_permissoes/janela_novo_usuario/
janela_permissoes_usuario/janela_redefinir_senha/excluir_usuario do sistema
desktop (sistema_epi.py, linhas 891-1040), mesmas validações de negócio
(login único, nunca remover/excluir o último admin). Todas as rotas são
admin-only (@admin_required) — não usa @requer_permissao, esse módulo não
entra no dict de permissões (mesma regra do desktop)."""
import json
import sqlite3

from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user

from .. import auditoria
from ..constants import ACOES, MODULOS_GLOBAIS, MODULOS_PLANTA, PLANTAS, permissoes_vazias
from ..db import get_db
from ..decorators import admin_required
from ..security import gerar_hash

bp = Blueprint("usuarios", __name__)


def _coletar_permissoes(form):
    """Reconstrói {"global": {...}, "plantas": {...}} a partir dos checkboxes
    do form (ver comentário no topo de usuarios/_grade_permissoes.html pro
    formato exato dos nomes dos campos)."""
    permissoes = permissoes_vazias()
    for modulo in MODULOS_GLOBAIS:
        for acao in ACOES:
            if form.get(f"permg_{modulo}_{acao}"):
                permissoes["global"][modulo][acao] = True

    for planta in PLANTAS:
        if not form.get(f"planta_ativa_{planta}"):
            continue
        grade = {m: {a: False for a in ACOES} for m in MODULOS_PLANTA}
        for modulo in MODULOS_PLANTA:
            for acao in ACOES:
                if form.get(f"permp_{planta}_{modulo}_{acao}"):
                    grade[modulo][acao] = True
        permissoes["plantas"][planta] = grade

    return permissoes


def _contexto_grade(permissoes_atuais):
    return {
        "plantas": PLANTAS,
        "modulos_planta": MODULOS_PLANTA,
        "modulos_globais": MODULOS_GLOBAIS,
        "acoes": ACOES,
        "permissoes_atuais": permissoes_atuais,
    }


@bp.route("/")
@admin_required
def index():
    db = get_db()
    linhas = db.execute("SELECT id, login, is_admin, permissoes FROM usuarios ORDER BY login").fetchall()
    usuarios = []
    for r in linhas:
        permissoes = json.loads(r["permissoes"]) if r["permissoes"] else permissoes_vazias()
        plantas_usuario = list(permissoes.get("plantas", {}).keys())
        usuarios.append({"id": r["id"], "login": r["login"], "is_admin": r["is_admin"], "plantas": plantas_usuario})
    return render_template("usuarios/index.html", usuarios=usuarios)


@bp.route("/novo", methods=["GET", "POST"])
@admin_required
def novo():
    if request.method == "POST":
        login = (request.form.get("login") or "").strip().upper()
        senha = request.form.get("senha") or ""
        is_admin_marcado = bool(request.form.get("is_admin"))
        permissoes = _coletar_permissoes(request.form)

        if not login or not senha:
            flash("Login e senha são obrigatórios.", "erro")
            return render_template(
                "usuarios/novo.html", login=login, is_admin_atual=is_admin_marcado,
                **_contexto_grade(permissoes),
            )

        db = get_db()
        try:
            db.execute(
                "INSERT INTO usuarios (login, senha_hash, is_admin, permissoes) VALUES (?,?,?,?)",
                (login, gerar_hash(senha), int(is_admin_marcado), json.dumps(permissoes)),
            )
            db.commit()
        except sqlite3.IntegrityError:
            flash(f"Já existe um usuário com o login '{login}'.", "erro")
            return render_template(
                "usuarios/novo.html", login=login, is_admin_atual=is_admin_marcado,
                **_contexto_grade(permissoes),
            )

        auditoria.registrar("usuario_criado", detalhe=login, usuario_id=current_user.id, login=current_user.login)
        flash(f"Usuário '{login}' criado com sucesso!", "sucesso")
        return redirect(url_for("usuarios.index"))

    return render_template(
        "usuarios/novo.html", login="", is_admin_atual=False,
        **_contexto_grade(permissoes_vazias()),
    )


@bp.route("/<int:usuario_id>/permissoes", methods=["GET", "POST"])
@admin_required
def permissoes(usuario_id):
    db = get_db()
    usuario = db.execute("SELECT id, login, is_admin, permissoes FROM usuarios WHERE id=?", (usuario_id,)).fetchone()
    if usuario is None:
        flash("Usuário não encontrado.", "erro")
        return redirect(url_for("usuarios.index"))

    if request.method == "POST":
        admin_marcado = bool(request.form.get("is_admin"))
        permissoes_novas = _coletar_permissoes(request.form)

        if not admin_marcado:
            total_admins = db.execute("SELECT COUNT(*) FROM usuarios WHERE is_admin=1").fetchone()[0]
            if usuario["is_admin"] and total_admins <= 1:
                flash("Não é possível remover o último administrador do sistema.", "erro")
                return render_template(
                    "usuarios/permissoes.html", usuario=usuario, is_admin_atual=admin_marcado,
                    **_contexto_grade(permissoes_novas),
                )

        db.execute(
            "UPDATE usuarios SET is_admin=?, permissoes=? WHERE id=?",
            (int(admin_marcado), json.dumps(permissoes_novas), usuario_id),
        )
        db.commit()
        auditoria.registrar(
            "permissoes_alteradas", detalhe=usuario["login"], usuario_id=current_user.id, login=current_user.login
        )
        flash("Permissões atualizadas! (é preciso relogar para valer)", "sucesso")
        return redirect(url_for("usuarios.index"))

    permissoes_atuais = json.loads(usuario["permissoes"]) if usuario["permissoes"] else permissoes_vazias()
    return render_template(
        "usuarios/permissoes.html", usuario=usuario, is_admin_atual=bool(usuario["is_admin"]),
        **_contexto_grade(permissoes_atuais),
    )


@bp.route("/<int:usuario_id>/senha", methods=["GET", "POST"])
@admin_required
def senha(usuario_id):
    db = get_db()
    usuario = db.execute("SELECT id, login FROM usuarios WHERE id=?", (usuario_id,)).fetchone()
    if usuario is None:
        flash("Usuário não encontrado.", "erro")
        return redirect(url_for("usuarios.index"))

    if request.method == "POST":
        nova_senha = request.form.get("senha") or ""
        if not nova_senha:
            flash("Digite a nova senha.", "erro")
            return redirect(url_for("usuarios.senha", usuario_id=usuario_id))

        db.execute("UPDATE usuarios SET senha_hash=? WHERE id=?", (gerar_hash(nova_senha), usuario_id))
        db.commit()
        auditoria.registrar(
            "senha_redefinida", detalhe=usuario["login"], usuario_id=current_user.id, login=current_user.login
        )
        flash("Senha redefinida!", "sucesso")
        return redirect(url_for("usuarios.index"))

    return render_template("usuarios/senha.html", usuario=usuario)


@bp.route("/<int:usuario_id>/excluir", methods=["POST"])
@admin_required
def excluir(usuario_id):
    db = get_db()
    usuario = db.execute("SELECT id, login, is_admin FROM usuarios WHERE id=?", (usuario_id,)).fetchone()
    if usuario is None:
        flash("Usuário não encontrado.", "erro")
        return redirect(url_for("usuarios.index"))

    if usuario["login"] == current_user.login:
        flash("Você não pode excluir o próprio usuário logado.", "erro")
        return redirect(url_for("usuarios.index"))

    total_admins = db.execute("SELECT COUNT(*) FROM usuarios WHERE is_admin=1").fetchone()[0]
    if usuario["is_admin"] and total_admins <= 1:
        flash("Não é possível excluir o último administrador do sistema.", "erro")
        return redirect(url_for("usuarios.index"))

    db.execute("DELETE FROM usuarios WHERE id=?", (usuario_id,))
    db.commit()
    auditoria.registrar(
        "usuario_excluido", detalhe=usuario["login"], usuario_id=current_user.id, login=current_user.login
    )
    flash(f"Usuário '{usuario['login']}' excluído.", "sucesso")
    return redirect(url_for("usuarios.index"))


@bp.route("/log")
@admin_required
def log():
    db = get_db()
    filtro_acao = (request.args.get("acao") or "").strip()
    filtro_login = (request.args.get("login") or "").strip()

    query = "SELECT login, acao, detalhe, ip, data_hora FROM log_auditoria WHERE 1=1"
    params = []
    if filtro_acao:
        query += " AND acao = ?"
        params.append(filtro_acao)
    if filtro_login:
        query += " AND login LIKE ?"
        params.append(f"%{filtro_login}%")

    registros = db.execute(query + " ORDER BY id DESC LIMIT 300", params).fetchall()
    acoes_existentes = [
        r[0] for r in db.execute("SELECT DISTINCT acao FROM log_auditoria ORDER BY acao")
    ]
    return render_template(
        "usuarios/log.html", registros=registros, acoes_existentes=acoes_existentes,
        filtro_acao=filtro_acao, filtro_login=filtro_login,
    )
