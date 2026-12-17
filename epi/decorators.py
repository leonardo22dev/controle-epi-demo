"""Checagem central de permissão — equivalente web do self.pode() do sistema
desktop, mas aplicada em toda rota que lê/muda dado (nunca só escondendo
link/botão no template, que era a inconsistência do app antigo).

Dois níveis pros 5 módulos ligados a planta (LANÇAMENTO/HISTÓRICO/ESTOQUE/
TROCAS/FICHAS EPI):
  1. @requer_permissao(modulo, acao) no nível da rota — barra quem não tem
     essa permissão em NENHUMA planta (gate geral do módulo).
  2. checar_permissao_planta(planta, modulo, acao) chamado DENTRO da view,
     assim que a planta específica sendo lida/alterada é conhecida — é essa
     chamada que garante que um usuário só vinculado à Matriz não consiga
     agir/ver dados de uma Filial só trocando o "?planta=" da URL.
Pro único módulo global (FUNCIONÁRIOS) e pra USUÁRIOS (admin-only), só o
nível 1 (ou @admin_required) é necessário — não há planta envolvida.
"""
from functools import wraps

from flask import abort
from flask_login import current_user, login_required


def requer_permissao(modulo, acao="ver"):
    def decorator(f):
        @wraps(f)
        @login_required
        def wrapper(*args, **kwargs):
            if not current_user.tem_permissao(modulo, acao):
                abort(403)
            return f(*args, **kwargs)
        return wrapper
    return decorator


def checar_permissao_planta(planta, modulo, acao="ver"):
    if not current_user.tem_permissao(modulo, acao, planta=planta):
        abort(403)


def admin_required(f):
    @wraps(f)
    @login_required
    def wrapper(*args, **kwargs):
        if not current_user.is_admin:
            abort(403)
        return f(*args, **kwargs)
    return wrapper
