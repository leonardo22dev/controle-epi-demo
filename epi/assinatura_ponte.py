"""Confiança entre o servidor e a ponte de biometria da estação.

O PROBLEMA: a conferência da digital precisa acontecer na estação, porque
só ela tem o leitor — o SDK recusa comparar sem o aparelho (medido: erro -8
numa máquina sem leitor), e o servidor em produção roda numa VM. Mas se o
servidor simplesmente aceitasse o que o navegador diz ("pode confiar,
bateu"), qualquer pessoa com o console aberto confirmaria o recebimento de
EPI no lugar de outra. A ficha deixaria de valer como prova.

A SOLUÇÃO: servidor e ponte compartilham um segredo, e cada conferência é
um desafio assinado nos dois sentidos.

  1. O servidor emite um DESAFIO: um número de uso único (nonce) mais o
     template cadastrado da pessoa, assinado por ele.
  2. A ponte confere a assinatura do servidor antes de agir — assim o
     navegador não consegue mandar a ponte comparar contra um template que
     ele mesmo escolheu (o próprio dedo, por exemplo).
  3. A ponte lê o dedo, compara e devolve o veredito ASSINADO.
  4. O servidor confere a assinatura da ponte e que o nonce ainda vale.

O navegador carrega os dados de um lado pro outro e não consegue forjar
nada: não tem o segredo. E não consegue reaproveitar um veredito bom de
antes, porque o nonce só vale uma vez.

O segredo fica em PONTE_SEGREDO, igual nos dois lados. Sem ele configurado
este caminho fica DESLIGADO — e desligado significa recusar, nunca aceitar
sem conferir.
"""
import hashlib
import hmac
import os
import secrets
from datetime import datetime, timedelta

from flask import current_app

# Quanto tempo um desafio vale. Curto de propósito: é o tempo de encostar o
# dedo, não de guardar pra usar depois.
VALIDADE_DESAFIO_S = 180


def _segredo():
    segredo = (current_app.config.get("PONTE_SEGREDO") or "").strip()
    return segredo or None


def configurado():
    return _segredo() is not None


def _assinar(segredo, partes):
    """HMAC-SHA256 sobre os campos, separados por "|".

    Os campos entram na assinatura em ordem fixa e com separador explícito
    pra não existir ambiguidade: sem isso, ("ab","c") e ("a","bc") gerariam
    a mesma mensagem e uma assinatura valeria para as duas.
    """
    mensagem = "|".join(str(p) for p in partes).encode("utf-8")
    return hmac.new(segredo.encode("utf-8"), mensagem, hashlib.sha256).hexdigest()


def _impressao(template):
    """Resumo do template, pra assinatura não carregar o template inteiro."""
    return hashlib.sha256((template or "").encode("ascii", "ignore")).hexdigest()


# --- desafio (servidor -> ponte) -------------------------------------------

def criar_desafio(db, funcionario_id, template):
    """Gera o desafio assinado. Devolve o dicionário que vai pro navegador."""
    segredo = _segredo()
    if not segredo:
        return None
    nonce = secrets.token_hex(16)
    expira = datetime.now() + timedelta(seconds=VALIDADE_DESAFIO_S)
    db.execute(
        "INSERT INTO desafios_digital (nonce, funcionario_id, impressao_template, "
        "criado_em, expira_em, usado_em) VALUES (?,?,?,?,?,NULL)",
        # expira_em em ISO (aaaa-mm-dd hh:mm:ss) de proposito: e comparado
        # como TEXTO na limpeza, e dd/mm/aaaa como texto nao e cronologico
        # ("01/12" viria antes de "30/11"). criado_em fica em BR, que e so
        # pra leitura humana.
        (nonce, funcionario_id, _impressao(template),
         datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
         expira.strftime("%Y-%m-%d %H:%M:%S")),
    )
    db.commit()
    return {
        "nonce": nonce,
        "template": template,
        "assinatura": _assinar(segredo, ("desafio", nonce, _impressao(template))),
    }


# --- veredito (ponte -> servidor) ------------------------------------------

def conferir_veredito(db, funcionario_id, nonce, bateu, score, assinatura):
    """Valida o veredito que voltou da ponte. Devolve (ok, erro).

    Consome o nonce quando ele é válido — inclusive se o veredito for
    "não bateu". Caso contrário daria pra ficar tentando dedo atrás de dedo
    no mesmo desafio até algum passar.
    """
    segredo = _segredo()
    if not segredo:
        return False, (
            "A conferência por digital não está configurada neste servidor "
            "(PONTE_SEGREDO). Nada foi lançado."
        )

    linha = db.execute(
        "SELECT funcionario_id, impressao_template, expira_em, usado_em "
        "FROM desafios_digital WHERE nonce=?", (nonce or "",)
    ).fetchone()
    if linha is None:
        return False, "Conferência inválida (desafio desconhecido). Tente de novo."
    if linha["usado_em"]:
        return False, "Essa conferência já foi usada. Faça a leitura de novo."
    if linha["funcionario_id"] != funcionario_id:
        return False, "A conferência não é desta pessoa. Nada foi lançado."
    try:
        expira = datetime.strptime(linha["expira_em"], "%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        return False, "Conferência inválida. Tente de novo."
    if datetime.now() > expira:
        return False, "A leitura demorou demais e expirou. Encoste o dedo de novo."

    esperada = _assinar(segredo, ("veredito", nonce, "1" if bateu else "0", score))
    if not hmac.compare_digest(esperada, (assinatura or "")):
        return False, (
            "A conferência não veio assinada pela ponte desta estação. "
            "Nada foi lançado."
        )

    db.execute(
        "UPDATE desafios_digital SET usado_em=? WHERE nonce=?",
        (datetime.now().strftime("%d/%m/%Y %H:%M:%S"), nonce),
    )
    db.commit()

    if not bateu:
        return False, None  # assinatura boa, digital é que não confere
    return True, None


def limpar_antigos(db):
    """Remove desafios vencidos. Chamado de vez em quando pra tabela não
    crescer sem limite — não é dado de negócio, é rascunho de segundos."""
    db.execute(
        "DELETE FROM desafios_digital WHERE expira_em < ?",
        (datetime.now().strftime("%Y-%m-%d %H:%M:%S"),),
    )
