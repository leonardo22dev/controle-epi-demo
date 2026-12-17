"""Log de auditoria mínimo (login OK/falho, gestão de usuários e permissões),
gravado na tabela log_auditoria do próprio gestao_epi.db — consultável pelos
admins sem precisar abrir log de servidor."""
from datetime import datetime

from flask import request

from .db import get_db


def registrar(acao, detalhe="", usuario_id=None, login=None):
    db = get_db()
    db.execute(
        "INSERT INTO log_auditoria (usuario_id, login, acao, detalhe, ip, data_hora) VALUES (?,?,?,?,?,?)",
        (usuario_id, login, acao, detalhe, request.remote_addr, datetime.now().strftime("%d/%m/%Y %H:%M:%S")),
    )
    db.commit()
