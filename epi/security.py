"""Hash de senha com salt (PBKDF2 via Werkzeug) + migração transparente do hash
legado do sistema desktop (SHA-256 puro, sem salt).

Todo usuário criado pelo sistema desktop antigo tem esse hash legado — não só o
admin padrão. A migração acontece no primeiro login bem-sucedido de cada um
(ver verificar_senha), sem exigir troca de senha de ninguém.
"""
import hashlib
import hmac

from werkzeug.security import check_password_hash, generate_password_hash


def _hash_legado(senha):
    return hashlib.sha256(senha.encode("utf-8")).hexdigest()


def _eh_hash_legado(hash_salvo):
    # Hash do Werkzeug sempre tem o formato "metodo$salt$hash". O hash legado é
    # hex puro de 64 caracteres (sha256), sem "$".
    return "$" not in (hash_salvo or "")


def gerar_hash(senha):
    return generate_password_hash(senha)


def verificar_senha(senha, hash_salvo):
    """Retorna (confere, hash_novo). Se confere==True e hash_novo não é None,
    quem chamou deve regravar hash_novo no banco (upgrade lazy do hash legado)."""
    if not hash_salvo:
        return False, None
    if _eh_hash_legado(hash_salvo):
        confere = hmac.compare_digest(_hash_legado(senha), hash_salvo)
        return confere, (gerar_hash(senha) if confere else None)
    return check_password_hash(hash_salvo, senha), None
