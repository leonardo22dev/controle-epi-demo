import os
import random
import sqlite3
import uuid

from flask import Blueprint, current_app, flash, redirect, render_template, request, send_file, url_for
from flask_login import current_user
from werkzeug.utils import secure_filename

from ..constants import PLANTAS
from ..decorators import checar_permissao_planta, requer_permissao
from .. import ca as ca_epi
from ..db import get_db
from ..exportacao import gerar_download_excel
from ..utils import data_br_para_iso, data_hoje_br, data_iso_para_br

bp = Blueprint("estoque", __name__)


def _gerar_codigo_interno():
    """13 dígitos, no formato de um código de barras comum — usado quando o
    campo é deixado em branco no cadastro."""
    return "".join(random.choices("0123456789", k=13))


def _pasta_docs_ca():
    """Pasta 'docs_ca/' na raiz do projeto (irmã do gestao_epi.db) — mesmo
    raciocínio de _pasta_fichas_raiz() em fichas.py: fora de epi/static pra
    não ficar acessível direto por URL, só pela rota de download (que checa
    permissão/planta antes de servir)."""
    return os.path.join(os.path.dirname(current_app.root_path), "docs_ca")


def _salvar_documento_ca(arquivo):
    """Salva o arquivo enviado com um nome único (evita colisão/sobrescrita
    entre EPIs diferentes) preservando a extensão original, devolve o nome
    gravado (é isso que vai pra coluna documento_ca)."""
    extensao = os.path.splitext(secure_filename(arquivo.filename))[1]
    nome_gravado = f"{uuid.uuid4().hex}{extensao}"
    pasta = _pasta_docs_ca()
    os.makedirs(pasta, exist_ok=True)
    arquivo.save(os.path.join(pasta, nome_gravado))
    return nome_gravado


@bp.route("/")
@requer_permissao("ESTOQUE", "ver")
def index():
    plantas_permitidas = current_user.plantas_atribuidas("ESTOQUE", "ver")
    planta = request.args.get("planta") or (plantas_permitidas[0] if plantas_permitidas else None)
    checar_permissao_planta(planta, "ESTOQUE", "ver")

    db = get_db()
    epis = db.execute(
        "SELECT id, codigo_barras, nome, ca, estoque, validade_meses, tamanho, vencimento_ca, documento_ca "
        "FROM epis WHERE planta=?",
        (planta,),
    ).fetchall()
    # Situação do CA por item + um resumo. O resumo existe porque hoje a
    # maioria dos EPIs não tem vencimento preenchido: sem dizer isso em voz
    # alta, o bloqueio de CA vencido daria uma sensação de proteção que ele
    # só tem onde o dado existe.
    linhas = []
    resumo = {ca_epi.VENCIDO: 0, ca_epi.VENCE_EM_BREVE: 0, ca_epi.SEM_DATA: 0, ca_epi.OK: 0}
    for epi in epis:
        item = dict(epi)
        item["situacao_ca"], item["dias_ca"] = ca_epi.situacao(epi["vencimento_ca"])
        item["rotulo_ca"] = ca_epi.rotulo(item["situacao_ca"], item["dias_ca"])
        resumo[item["situacao_ca"]] += 1
        linhas.append(item)

    return render_template(
        "estoque/index.html", epis=linhas, planta=planta, plantas=plantas_permitidas,
        resumo_ca=resumo,
    )


@bp.route("/exportar")
@requer_permissao("ESTOQUE", "ver")
def exportar():
    plantas_permitidas = current_user.plantas_atribuidas("ESTOQUE", "ver")
    planta = request.args.get("planta") or (plantas_permitidas[0] if plantas_permitidas else None)
    checar_permissao_planta(planta, "ESTOQUE", "ver")

    db = get_db()
    epis = db.execute(
        "SELECT id, codigo_barras, nome, ca, estoque, validade_meses, tamanho, vencimento_ca, documento_ca "
        "FROM epis WHERE planta=?",
        (planta,),
    ).fetchall()

    colunas = [
        ("id", "ID"), ("codigo_barras", "Código"), ("nome", "Nome"), ("ca", "CA"),
        ("estoque", "Saldo"), ("validade_meses", "Tempo de troca do EPI (dias)"), ("tamanho", "Tamanho"),
        ("vencimento_ca", "Vencimento do CA"),
    ]
    return gerar_download_excel(epis, colunas, "Estoque", "estoque.xlsx")


@bp.route("/transferencia", methods=["GET", "POST"])
@requer_permissao("TRANSFERÊNCIAS", "ver")
def transferencia():
    """Move quantidade de um EPI da planta atual (origem) pra outra planta
    (destino) — se o EPI (mesmo código de barras) ainda não existir cadastrado
    na planta destino, cria ele lá com a quantidade transferida; se já
    existir, só soma ao saldo de lá. Registrado em transferencias_estoque
    pra rastreabilidade (de onde saiu, pra onde foi, quanto, quando, quem).

    Permissão (ver o comentário de TRANSFERÊNCIAS em epi/constants.py): a
    planta de ORIGEM manda. "ver" abre a tela e o histórico dela; "editar" é
    o que autoriza o envio. A planta de DESTINO não exige permissão — ela só
    recebe saldo, e tudo fica registrado."""
    plantas_permitidas = current_user.plantas_atribuidas("TRANSFERÊNCIAS", "ver")
    planta_origem = request.args.get("planta") or (plantas_permitidas[0] if plantas_permitidas else None)
    checar_permissao_planta(planta_origem, "TRANSFERÊNCIAS", "ver")

    db = get_db()
    pode_enviar = current_user.tem_permissao("TRANSFERÊNCIAS", "editar", planta=planta_origem)
    destinos_permitidos = [p for p in PLANTAS if p != planta_origem] if pode_enviar else []

    if request.method == "POST":
        checar_permissao_planta(planta_origem, "TRANSFERÊNCIAS", "editar")

        def voltar():
            return redirect(url_for("estoque.transferencia", planta=planta_origem))

        epi = db.execute(
            "SELECT id, codigo_barras, nome, ca, tamanho, estoque, validade_meses, planta "
            "FROM epis WHERE id=?",
            (request.form.get("epi_id"),),
        ).fetchone()
        if not epi or epi["planta"] != planta_origem:
            flash("EPI não encontrado nessa planta.", "erro")
            return voltar()

        # O destino não passa por checagem de permissão: a autorização é
        # sobre tirar material da ORIGEM (ver o docstring). Basta ser uma
        # planta válida e diferente da de origem.
        planta_destino = (request.form.get("planta_destino") or "").strip()
        if planta_destino not in PLANTAS or planta_destino == planta_origem:
            flash("Selecione uma planta de destino diferente da origem.", "erro")
            return voltar()

        try:
            qtd = int(request.form.get("quantidade"))
            if qtd <= 0:
                raise ValueError
        except (TypeError, ValueError):
            flash("Quantidade inválida. Informe um número inteiro maior que zero.", "erro")
            return voltar()

        if qtd > epi["estoque"]:
            flash(f"Saldo insuficiente em {planta_origem} ({epi['estoque']} disponível).", "erro")
            return voltar()

        db.execute("UPDATE epis SET estoque = estoque - ? WHERE id=?", (qtd, epi["id"]))

        # epi_destino_id: quando o nome/código de barras não bate igual entre
        # as plantas (cadastro divergente, mesmo EPI físico com códigos
        # diferentes em cada planta), a tela deixa escolher manualmente pra
        # qual EPI já cadastrado na planta destino o saldo deve ir, em vez de
        # confiar cegamente no casamento por código de barras (que criaria um
        # EPI duplicado lá). Vazio = comportamento de sempre (acha por código
        # de barras, cria novo se não achar).
        epi_destino_id = (request.form.get("epi_destino_id") or "").strip()
        epi_destino = None
        if epi_destino_id:
            epi_destino = db.execute(
                "SELECT id FROM epis WHERE id=? AND planta=?", (epi_destino_id, planta_destino)
            ).fetchone()
            if not epi_destino:
                flash("O EPI de destino escolhido não pertence à planta selecionada.", "erro")
                return voltar()
        else:
            epi_destino = db.execute(
                "SELECT id FROM epis WHERE codigo_barras=? AND planta=?",
                (epi["codigo_barras"], planta_destino),
            ).fetchone()

        if epi_destino:
            db.execute("UPDATE epis SET estoque = estoque + ? WHERE id=?", (qtd, epi_destino["id"]))
        else:
            db.execute(
                "INSERT INTO epis (codigo_barras, nome, ca, estoque, validade_meses, tamanho, planta) "
                "VALUES (?,?,?,?,?,?,?)",
                (epi["codigo_barras"], epi["nome"], epi["ca"], qtd, epi["validade_meses"], epi["tamanho"], planta_destino),
            )

        db.execute(
            "INSERT INTO transferencias_estoque (epi_nome, codigo_barras, tamanho, planta_origem, planta_destino, "
            "quantidade, data, usuario_id, login) VALUES (?,?,?,?,?,?,?,?,?)",
            (epi["nome"], epi["codigo_barras"], epi["tamanho"], planta_origem, planta_destino, qtd,
             data_hoje_br(), current_user.id, current_user.login),
        )
        db.commit()
        nome_log = f"{epi['nome']} (Tam {epi['tamanho']})" if epi["tamanho"] else epi["nome"]
        flash(f"{qtd}x {nome_log} transferido(s) de {planta_origem} para {planta_destino}.", "sucesso")
        return voltar()

    epis_origem = db.execute(
        "SELECT id, codigo_barras, nome, ca, tamanho, estoque FROM epis WHERE planta=? ORDER BY nome",
        (planta_origem,),
    ).fetchall()
    historico = db.execute(
        "SELECT epi_nome, codigo_barras, tamanho, planta_origem, planta_destino, quantidade, data "
        "FROM transferencias_estoque WHERE planta_origem=? OR planta_destino=? ORDER BY id DESC LIMIT 15",
        (planta_origem, planta_origem),
    ).fetchall()

    # Catálogo de cada planta de destino possível, pra tela oferecer "jogar
    # pra esse EPI que já existe lá" quando o código de barras não casa igual
    # entre as plantas (ver comentário no POST, em epi_destino_id).
    epis_por_planta_destino = {
        p: [dict(row) for row in db.execute(
            "SELECT id, nome, ca, tamanho FROM epis WHERE planta=? ORDER BY nome", (p,)
        ).fetchall()]
        for p in destinos_permitidos
    }

    return render_template(
        "estoque/transferencia.html",
        epis=epis_origem, planta_origem=planta_origem, plantas_permitidas=plantas_permitidas,
        destinos_permitidos=destinos_permitidos, pode_enviar=pode_enviar, historico=historico,
        epis_por_planta_destino=epis_por_planta_destino,
    )


@bp.route("/novo", methods=["GET", "POST"])
@requer_permissao("ESTOQUE", "editar")
def novo():
    plantas_permitidas = current_user.plantas_atribuidas("ESTOQUE", "editar")
    planta_atual = request.args.get("planta") or (plantas_permitidas[0] if plantas_permitidas else None)

    if request.method == "POST":
        codigo_barras = (request.form.get("codigo_barras") or "").strip()
        nome = (request.form.get("nome") or "").strip()
        ca = (request.form.get("ca") or "").strip()
        tamanho = (request.form.get("tamanho") or "").strip()
        vencimento_ca = data_iso_para_br(request.form.get("vencimento_ca")) or None
        planta = request.form.get("planta") or planta_atual
        checar_permissao_planta(planta, "ESTOQUE", "editar")

        if not nome:
            flash("Nome é obrigatório.", "erro")
            return render_template(
                "estoque/novo.html", plantas=plantas_permitidas, planta_atual=planta, form=request.form
            )

        try:
            estoque_ini = int(request.form.get("estoque")) if (request.form.get("estoque") or "").strip() else 0
            validade = int(request.form.get("validade")) if (request.form.get("validade") or "").strip() else 0
        except ValueError:
            flash("Estoque Inicial e Validade devem ser números inteiros.", "erro")
            return render_template(
                "estoque/novo.html", plantas=plantas_permitidas, planta_atual=planta, form=request.form
            )

        arquivo_ca = request.files.get("documento_ca")
        documento_ca = _salvar_documento_ca(arquivo_ca) if (arquivo_ca and arquivo_ca.filename) else None

        db = get_db()
        # Código de barras em branco -> gera um código interno (só dígitos,
        # com a cara de um código normal) pra não expor no formulário que o
        # campo é opcional. Colisão do código gerado é praticamente
        # impossível, mas tenta de novo algumas vezes por segurança.
        codigo_para_gravar = codigo_barras or _gerar_codigo_interno()
        gravado = False
        for _tentativa in range(5):
            try:
                db.execute(
                    "INSERT INTO epis (codigo_barras, nome, ca, estoque, validade_meses, tamanho, planta, "
                    "vencimento_ca, documento_ca) VALUES (?,?,?,?,?,?,?,?,?)",
                    (codigo_para_gravar, nome, ca, estoque_ini, validade, tamanho or None, planta,
                     vencimento_ca, documento_ca),
                )
                db.commit()
                gravado = True
                break
            except sqlite3.IntegrityError:
                if codigo_barras:
                    flash(
                        f"Já existe um EPI cadastrado com o código de barras '{codigo_barras}' na planta "
                        f"'{planta}'. Se este é um tamanho diferente do mesmo EPI (mesmo CA), confira se "
                        f"digitou o código de barras correto desse tamanho específico — cada tamanho "
                        f"precisa ter seu próprio código de barras.",
                        "erro",
                    )
                    return render_template(
                        "estoque/novo.html", plantas=plantas_permitidas, planta_atual=planta, form=request.form
                    )
                codigo_para_gravar = _gerar_codigo_interno()

        if not gravado:
            flash("Não foi possível cadastrar agora. Tente novamente.", "erro")
            return render_template(
                "estoque/novo.html", plantas=plantas_permitidas, planta_atual=planta, form=request.form
            )

        flash(f"EPI '{nome}' cadastrado com sucesso.", "sucesso")
        return redirect(url_for("estoque.index", planta=planta))

    checar_permissao_planta(planta_atual, "ESTOQUE", "editar")
    return render_template("estoque/novo.html", plantas=plantas_permitidas, planta_atual=planta_atual, form=None)


@bp.route("/<int:epi_id>/editar", methods=["GET", "POST"])
@requer_permissao("ESTOQUE", "editar")
def editar(epi_id):
    db = get_db()
    epi = db.execute(
        "SELECT id, codigo_barras, nome, ca, tamanho, validade_meses, planta, vencimento_ca, documento_ca "
        "FROM epis WHERE id=?",
        (epi_id,),
    ).fetchone()
    if not epi:
        flash("EPI não encontrado.", "erro")
        return redirect(url_for("estoque.index"))
    checar_permissao_planta(epi["planta"], "ESTOQUE", "editar")

    if request.method == "POST":
        codigo_barras = (request.form.get("codigo_barras") or "").strip()
        nome = (request.form.get("nome") or "").strip()
        ca = (request.form.get("ca") or "").strip()
        tamanho = (request.form.get("tamanho") or "").strip() or None
        vencimento_ca = data_iso_para_br(request.form.get("vencimento_ca")) or None

        if not codigo_barras or not nome:
            flash("Código de Barras e Nome são obrigatórios.", "erro")
            return render_template("estoque/editar.html", epi=epi, form=request.form)

        try:
            validade = int(request.form.get("validade")) if (request.form.get("validade") or "").strip() else 0
        except ValueError:
            flash("Validade deve ser um número inteiro.", "erro")
            return render_template("estoque/editar.html", epi=epi, form=request.form)

        # Documento do CA: arquivo novo substitui o antigo; checkbox "remover"
        # some com o antigo sem subir um novo; sem nenhum dos dois, mantém o
        # que já estava.
        documento_ca = epi["documento_ca"]
        arquivo_ca = request.files.get("documento_ca")
        documento_antigo_para_apagar = None
        if arquivo_ca and arquivo_ca.filename:
            documento_ca = _salvar_documento_ca(arquivo_ca)
            documento_antigo_para_apagar = epi["documento_ca"]
        elif request.form.get("remover_documento_ca"):
            documento_ca = None
            documento_antigo_para_apagar = epi["documento_ca"]

        try:
            db.execute(
                "UPDATE epis SET codigo_barras=?, nome=?, ca=?, tamanho=?, validade_meses=?, "
                "vencimento_ca=?, documento_ca=? WHERE id=?",
                (codigo_barras, nome, ca, tamanho, validade, vencimento_ca, documento_ca, epi_id),
            )
            # Propaga nome/CA/tamanho pros lançamentos já feitos desse EPI —
            # senão o Trocas (que casa entregas.epi_nome com epis.nome) some
            # com o histórico antigo, e as próximas Fichas geradas mostrariam
            # o nome/CA errado pra entregas já registradas.
            if nome != epi["nome"] or ca != (epi["ca"] or "") or tamanho != epi["tamanho"]:
                db.execute(
                    "UPDATE entregas SET epi_nome=?, ca=?, tamanho=? WHERE epi_nome=? AND planta=? "
                    "AND (tamanho = ? OR (tamanho IS NULL AND ? IS NULL))",
                    (nome, ca, tamanho, epi["nome"], epi["planta"], epi["tamanho"], epi["tamanho"]),
                )
            db.commit()
            if documento_antigo_para_apagar:
                try:
                    os.remove(os.path.join(_pasta_docs_ca(), documento_antigo_para_apagar))
                except OSError:
                    pass  # arquivo já não existia — não é motivo pra falhar a edição
        except sqlite3.IntegrityError:
            flash(
                f"Já existe outro EPI cadastrado com o código de barras '{codigo_barras}' na planta "
                f"'{epi['planta']}'.",
                "erro",
            )
            return render_template("estoque/editar.html", epi=epi, form=request.form)

        flash(f"EPI '{nome}' atualizado com sucesso.", "sucesso")
        return redirect(url_for("estoque.index", planta=epi["planta"]))

    return render_template("estoque/editar.html", epi=epi, form=None)


@bp.route("/<int:epi_id>/documento-ca")
@requer_permissao("ESTOQUE", "ver")
def documento_ca(epi_id):
    db = get_db()
    epi = db.execute("SELECT documento_ca, planta FROM epis WHERE id=?", (epi_id,)).fetchone()
    if not epi or not epi["documento_ca"]:
        flash("Nenhum documento de CA anexado.", "erro")
        return redirect(url_for("estoque.index"))
    checar_permissao_planta(epi["planta"], "ESTOQUE", "ver")
    caminho = os.path.join(_pasta_docs_ca(), epi["documento_ca"])
    if not os.path.exists(caminho):
        flash("Documento não encontrado (pode ter sido removido do servidor).", "erro")
        return redirect(url_for("estoque.index"))
    return send_file(caminho)


@bp.route("/<int:epi_id>/abastecer", methods=["GET", "POST"])
@requer_permissao("ESTOQUE", "editar")
def abastecer(epi_id):
    db = get_db()
    epi = db.execute(
        "SELECT id, nome, tamanho, planta FROM epis WHERE id=?", (epi_id,)
    ).fetchone()
    if not epi:
        flash("EPI não encontrado.", "erro")
        return redirect(url_for("estoque.index"))
    checar_permissao_planta(epi["planta"], "ESTOQUE", "editar")

    if request.method == "POST":
        try:
            qtd = int(request.form.get("quantidade"))
            if qtd <= 0:
                raise ValueError
        except (TypeError, ValueError):
            flash("Quantidade inválida. Informe um número inteiro maior que zero.", "erro")
            return redirect(url_for("estoque.abastecer", epi_id=epi_id))

        nf = (request.form.get("nf") or "").strip()
        data_entrada = data_hoje_br()  # sobrescrita abaixo se o form informar data válida
        data_informada = request.form.get("data")
        if data_informada:
            convertida = data_iso_para_br(data_informada)
            if convertida:
                data_entrada = convertida

        db.execute("UPDATE epis SET estoque = estoque + ? WHERE id=?", (qtd, epi_id))
        db.execute(
            "INSERT INTO historico_estoque (epi_id, qtd_entrada, data_entrada, nf) VALUES (?,?,?,?)",
            (epi_id, qtd, data_entrada, nf),
        )
        db.commit()
        flash(f"Entrada de {qtd}x registrada com sucesso.", "sucesso")
        return redirect(url_for("estoque.abastecer", epi_id=epi_id))

    ultimas = db.execute(
        "SELECT data_entrada, qtd_entrada, nf FROM historico_estoque WHERE epi_id=? ORDER BY id DESC LIMIT 5",
        (epi_id,),
    ).fetchall()
    return render_template(
        "estoque/abastecer.html",
        epi=epi,
        ultimas=ultimas,
        data_hoje_iso=data_br_para_iso(data_hoje_br()),
    )


@bp.route("/<int:epi_id>/conferir", methods=["GET", "POST"])
@requer_permissao("ESTOQUE", "excluir")
def conferir(epi_id):
    db = get_db()
    epi = db.execute(
        "SELECT id, nome, tamanho, planta FROM epis WHERE id=?", (epi_id,)
    ).fetchone()
    if not epi:
        flash("EPI não encontrado.", "erro")
        return redirect(url_for("estoque.index"))
    checar_permissao_planta(epi["planta"], "ESTOQUE", "excluir")

    if request.method == "POST":
        try:
            qtd = int(request.form.get("quantidade"))
        except (TypeError, ValueError):
            flash("Valor inválido", "erro")
            return redirect(url_for("estoque.conferir", epi_id=epi_id))

        db.execute("UPDATE epis SET estoque = estoque - ? WHERE id=?", (qtd, epi_id))
        db.commit()
        flash("Saldo ajustado com sucesso.", "sucesso")
        return redirect(url_for("estoque.index", planta=epi["planta"]))

    return render_template("estoque/conferir.html", epi=epi)
