from flask import Blueprint, flash, redirect, render_template, request, session, url_for
from flask_login import current_user, login_required, login_user, logout_user

from .. import auditoria
from ..auth import Usuario, buscar_usuario_por_login
from ..db import get_db
from ..extensions import limiter
from ..security import verificar_senha

bp = Blueprint("auth", __name__)


def _chave_por_login():
    return (request.form.get("login") or "").strip().upper() or "sem-login"


@bp.route("/login", methods=["GET", "POST"])
@limiter.limit("5 per minute", methods=["POST"])
@limiter.limit("20 per hour", methods=["POST"])
@limiter.limit("8 per hour", methods=["POST"], key_func=_chave_por_login)
def login():
    if current_user.is_authenticated:
        return redirect(url_for("core.index"))

    if request.method == "POST":
        login_digitado = (request.form.get("login") or "").strip()
        senha = request.form.get("senha") or ""
        row = buscar_usuario_por_login(login_digitado) if login_digitado and senha else None
        autenticado = False

        if row:
            confere, hash_novo = verificar_senha(senha, row["senha_hash"])
            if confere:
                autenticado = True
                if hash_novo:
                    db = get_db()
                    db.execute("UPDATE usuarios SET senha_hash=? WHERE id=?", (hash_novo, row["id"]))
                    db.commit()

        if autenticado:
            login_user(Usuario(row))
            session.permanent = True
            auditoria.registrar("login_ok", usuario_id=row["id"], login=row["login"])
            destino = request.args.get("next") or url_for("core.index")
            return redirect(destino)

        auditoria.registrar("login_falho", login=login_digitado or "(vazio)")
        flash("Usuário ou senha incorretos.", "erro")

    return render_template("auth/login.html")


@bp.route("/logout", methods=["POST"])
@login_required
def logout():
    auditoria.registrar("logout", usuario_id=current_user.id, login=current_user.login)
    logout_user()
    flash("Você saiu do sistema.", "sucesso")
    return redirect(url_for("auth.login"))
