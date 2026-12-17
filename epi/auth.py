"""Modelo de usuário do Flask-Login. Substitui o self.usuario_atual (dict em
memória) do sistema desktop: aqui, current_user é recarregado do banco a cada
request (user_loader), então uma revogação de permissão feita por um admin
passa a valer na próxima requisição do usuário afetado — não só no próximo
login como era no desktop."""
import json

from flask_login import UserMixin

from .constants import MODULOS_GLOBAIS, PLANTAS, permissoes_vazias
from .db import get_db


class Usuario(UserMixin):
    def __init__(self, row):
        self.id = str(row["id"])
        self.login = row["login"]
        self.is_admin = bool(row["is_admin"])
        self.permissoes = json.loads(row["permissoes"]) if row["permissoes"] else permissoes_vazias()

    def tem_permissao(self, modulo, acao="ver", planta=None):
        """Módulos globais (FUNCIONÁRIOS): permissão única, independente de planta.
        Módulos ligados a planta (os outros 5): se `planta` for informada, checa
        a permissão NAQUELA planta específica; se `planta` for None, checa se o
        usuário tem essa permissão em QUALQUER planta (usado só pra decidir se o
        módulo/aba aparece pra ele — a ação em si sempre exige a planta certa)."""
        if self.is_admin:
            return True
        if modulo in MODULOS_GLOBAIS:
            return bool(self.permissoes.get("global", {}).get(modulo, {}).get(acao, False))
        grades_planta = self.permissoes.get("plantas", {})
        if planta is not None:
            return bool(grades_planta.get(planta, {}).get(modulo, {}).get(acao, False))
        return any(bool(grade.get(modulo, {}).get(acao, False)) for grade in grades_planta.values())

    def plantas_atribuidas(self, modulo=None, acao="ver"):
        """Lista de plantas que o usuário pode acessar. Admin: todas. Usuário comum:
        se `modulo` for informado, só as plantas onde ele tem essa ação específica
        nesse módulo; senão, todas as plantas às quais ele está vinculado (mesmo
        que a permissão específica de cada módulo varie entre elas)."""
        if self.is_admin:
            return list(PLANTAS)
        grades_planta = self.permissoes.get("plantas", {})
        if modulo is None:
            return [p for p in PLANTAS if p in grades_planta]
        return [p for p in PLANTAS if grades_planta.get(p, {}).get(modulo, {}).get(acao, False)]


def buscar_usuario_por_id(user_id):
    row = get_db().execute("SELECT * FROM usuarios WHERE id = ?", (user_id,)).fetchone()
    return Usuario(row) if row else None


def buscar_usuario_por_login(login):
    login_normalizado = (login or "").strip().upper()
    return get_db().execute("SELECT * FROM usuarios WHERE login = ?", (login_normalizado,)).fetchone()


def init_login_manager(login_manager):
    @login_manager.user_loader
    def carregar_usuario(user_id):
        return buscar_usuario_por_id(user_id)
