"""Módulo FUNCIONÁRIOS — portado de sistema_epi.py (setup_funcionarios,
cadastrar_funcionario, importar_planilha_func, janela_editar_funcionario).
Mesmas queries/validações do desktop; a treeview + botões Editar/Cadastrar/
Importar viram, na web, uma tabela com ações por linha + formulários de card.

Adições (não existiam no sistema desktop):
- Data de admissão no cadastro/edição/import.
- Desligamento: funcionário desligado sai da listagem principal (só ativos),
  não pode mais receber EPI (bloqueado em lancamento.py) e some dos alertas
  de vencimento em trocas.py — mas o histórico de entregas dele continua
  intacto e consultável, e ele pode ser reativado a qualquer momento.
- Modelo de planilha Excel pra download, com as colunas exatas esperadas.
"""
import io
import sqlite3
from datetime import datetime

import pandas as pd
from flask import Blueprint, flash, redirect, render_template, request, send_file, url_for
from flask_login import current_user

from .. import auditoria, idbio, pins
from ..constants import PLANTAS
from ..db import get_db
from ..decorators import requer_permissao
from ..exportacao import gerar_download_excel
from ..utils import data_br_para_iso, data_hoje_br, data_iso_para_br, parse_data_br

bp = Blueprint("funcionarios", __name__)


def _normalizar_data_admissao(valor):
    """Aceita datetime/Timestamp do pandas (célula formatada como data no
    Excel) ou texto (dd/mm/aaaa ou aaaa-mm-dd). Retorna dd/mm/aaaa ou None."""
    if valor is None:
        return None
    if hasattr(valor, "strftime"):
        return valor.strftime("%d/%m/%Y")
    texto = str(valor).strip()
    if not texto or texto.lower() == "nat" or texto.lower() == "nan":
        return None
    if parse_data_br(texto):
        return texto
    try:
        return datetime.strptime(texto, "%Y-%m-%d").strftime("%d/%m/%Y")
    except ValueError:
        return None


@bp.route("/")
@requer_permissao("FUNCIONÁRIOS", "ver")
def index():
    busca = request.args.get("busca", "")
    db = get_db()
    funcionarios = db.execute(
        "SELECT f.id, f.nome, f.funcao, f.setor, f.data_admissao, "
        "(b.funcionario_id IS NOT NULL) AS tem_biometria, "
        "(a.funcionario_id IS NOT NULL) AS tem_assinatura, "
        "(r.funcionario_id IS NOT NULL) AS tem_rosto, "
        "(p.funcionario_id IS NOT NULL) AS tem_pin, "
        "(p.bloqueado_em IS NOT NULL) AS pin_bloqueado "
        "FROM funcionarios f "
        "LEFT JOIN biometrias b ON b.funcionario_id = f.id "
        "LEFT JOIN assinaturas a ON a.funcionario_id = f.id "
        "LEFT JOIN rostos r ON r.funcionario_id = f.id "
        "LEFT JOIN pins_funcionario p ON p.funcionario_id = f.id "
        "WHERE f.nome LIKE ? AND f.ativo = 1 ORDER BY f.nome",
        (f"%{busca}%",),
    ).fetchall()
    return render_template("funcionarios/index.html", funcionarios=funcionarios, busca=busca, plantas=PLANTAS)


@bp.route("/exportar")
@requer_permissao("FUNCIONÁRIOS", "ver")
def exportar():
    busca = request.args.get("busca", "")
    db = get_db()
    funcionarios = db.execute(
        "SELECT id, nome, funcao, setor, data_admissao FROM funcionarios "
        "WHERE nome LIKE ? AND ativo = 1 ORDER BY nome",
        (f"%{busca}%",),
    ).fetchall()
    colunas = [
        ("id", "ID"), ("nome", "Nome"), ("funcao", "Função"), ("setor", "Setor"), ("data_admissao", "Admissão"),
    ]
    return gerar_download_excel(funcionarios, colunas, "Pessoas", "pessoas.xlsx")


@bp.route("/novo", methods=["POST"])
@requer_permissao("FUNCIONÁRIOS", "editar")
def novo():
    nome = (request.form.get("nome") or "").strip()
    funcao = (request.form.get("funcao") or "").strip()
    setor = (request.form.get("setor") or "").strip()
    data_admissao = data_iso_para_br(request.form.get("data_admissao")) or None

    # Digital é opcional no cadastro — quem capturou manda o template pronto
    # (vindo da ponte local, ver epi/static/js/biometria.js) junto no mesmo
    # POST; sem captura, o campo chega vazio e o funcionário é criado sem
    # digital (dá pra cadastrar depois pelo botão "Digital" na listagem).
    template = (request.form.get("template") or "").strip()
    planta_cadastro = (request.form.get("planta_cadastro") or "").strip()
    consentimento = bool(request.form.get("consentimento"))

    if not nome:
        flash("Informe o nome da pessoa.", "erro")
        return redirect(url_for("funcionarios.index"))
    if template and not consentimento:
        flash("É necessário confirmar o consentimento da pessoa para cadastrar a digital.", "erro")
        return redirect(url_for("funcionarios.index"))

    db = get_db()
    try:
        cursor = db.execute(
            "INSERT INTO funcionarios (nome, funcao, setor, data_admissao, ativo) VALUES (?,?,?,?,1)",
            (nome, funcao, setor, data_admissao),
        )
        if template:
            agora = datetime.now().strftime("%d/%m/%Y %H:%M")
            db.execute(
                "INSERT INTO biometrias (funcionario_id, template, planta_cadastro, data_cadastro, consentimento_data) "
                "VALUES (?,?,?,?,?)",
                (cursor.lastrowid, template, planta_cadastro, agora, agora),
            )
        db.commit()
        if template:
            flash("Pessoa e digital cadastradas com sucesso.", "sucesso")
        else:
            flash("Pessoa cadastrada com sucesso.", "sucesso")
    except sqlite3.IntegrityError:
        flash("Já existe uma pessoa com esse nome.", "erro")

    return redirect(url_for("funcionarios.index"))


@bp.route("/<int:funcionario_id>/editar", methods=["GET", "POST"])
@requer_permissao("FUNCIONÁRIOS", "editar")
def editar(funcionario_id):
    db = get_db()

    if request.method == "POST":
        nome = (request.form.get("nome") or "").strip()
        funcao = (request.form.get("funcao") or "").strip()
        setor = (request.form.get("setor") or "").strip()
        data_admissao = data_iso_para_br(request.form.get("data_admissao")) or None

        if not nome:
            flash("Informe o nome da pessoa.", "erro")
            return redirect(url_for("funcionarios.editar", funcionario_id=funcionario_id))

        anterior = db.execute("SELECT nome FROM funcionarios WHERE id=?", (funcionario_id,)).fetchone()
        if anterior is None:
            flash("Pessoa não encontrada.", "erro")
            return redirect(url_for("funcionarios.index"))

        try:
            db.execute(
                "UPDATE funcionarios SET nome=?, funcao=?, setor=?, data_admissao=? WHERE id=?",
                (nome, funcao, setor, data_admissao, funcionario_id),
            )
            if nome != anterior["nome"]:
                # entregas.funcionario guarda o NOME, não o id (herança do
                # sistema desktop). Sem renomear aqui, corrigir um erro de
                # digitação no cadastro deixava todo o histórico de EPI da
                # pessoa órfão: as entregas continuavam no banco amarradas ao
                # nome velho, some da ficha dela e da tela de histórico, e não
                # aparece erro nenhum. Vai no mesmo commit do UPDATE acima —
                # se um falhar, nenhum dos dois vale.
                db.execute(
                    "UPDATE entregas SET funcionario=? WHERE funcionario=?",
                    (nome, anterior["nome"]),
                )
            db.commit()
            if nome != anterior["nome"]:
                auditoria.registrar(
                    "funcionario_renomeado",
                    detalhe=f"{anterior['nome']} -> {nome}",
                    usuario_id=current_user.id, login=current_user.login,
                )
            flash("Pessoa atualizada com sucesso.", "sucesso")
        except sqlite3.IntegrityError:
            flash("Já existe uma pessoa com esse nome.", "erro")
            return redirect(url_for("funcionarios.editar", funcionario_id=funcionario_id))

        return redirect(url_for("funcionarios.index"))

    funcionario = db.execute(
        "SELECT id, nome, funcao, setor, data_admissao FROM funcionarios WHERE id = ?", (funcionario_id,)
    ).fetchone()
    if funcionario is None:
        flash("Pessoa não encontrada.", "erro")
        return redirect(url_for("funcionarios.index"))

    data_admissao_iso = data_br_para_iso(funcionario["data_admissao"]) if funcionario["data_admissao"] else ""
    return render_template("funcionarios/editar.html", funcionario=funcionario, data_admissao_iso=data_admissao_iso)


@bp.route("/importar", methods=["POST"])
@requer_permissao("FUNCIONÁRIOS", "editar")
def importar():
    arquivo = request.files.get("arquivo")
    if not arquivo or not arquivo.filename:
        flash("Selecione um arquivo Excel para importar.", "erro")
        return redirect(url_for("funcionarios.index"))

    db = get_db()
    try:
        df = pd.read_excel(arquivo.stream)
        df.columns = [c.strip().capitalize() for c in df.columns]
        importados, ignorados = 0, 0
        for _, linha in df.iterrows():
            try:
                data_admissao = None
                if "Data de admissão" in df.columns:
                    data_admissao = _normalizar_data_admissao(linha.get("Data de admissão"))
                db.execute(
                    "INSERT INTO funcionarios (nome, funcao, setor, data_admissao, ativo) VALUES (?,?,?,?,1)",
                    (str(linha["Nome"]), str(linha["Função"]), str(linha["Setor"]), data_admissao),
                )
                importados += 1
            except Exception:
                ignorados += 1
                continue
        db.commit()
        if ignorados:
            flash(f"Importado com sucesso! {importados} adicionado(s), {ignorados} ignorado(s) (nome duplicado ou linha inválida).", "sucesso")
        else:
            flash(f"Importado com sucesso! {importados} pessoa(s) adicionada(s).", "sucesso")
    except Exception:
        flash("Colunas aceitas: Nome, Função, Setor, Data de Admissão (opcional). Baixe o modelo se tiver dúvida.", "erro")

    return redirect(url_for("funcionarios.index"))


@bp.route("/modelo-excel")
@requer_permissao("FUNCIONÁRIOS", "ver")
def modelo_excel():
    """Planilha de exemplo com as colunas exatas aceitas pela importação —
    baixa em branco (só o cabeçalho + 1 linha de exemplo)."""
    df = pd.DataFrame([
        {"Nome": "Fulano de Tal", "Função": "Soldador", "Setor": "Produção", "Data de Admissão": "01/03/2026"},
    ])
    buffer = io.BytesIO()
    df.to_excel(buffer, index=False, sheet_name="Pessoas")
    buffer.seek(0)
    return send_file(
        buffer,
        as_attachment=True,
        download_name="modelo_importacao_pessoas.xlsx",
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


@bp.route("/desligados")
@requer_permissao("FUNCIONÁRIOS", "ver")
def desligados():
    busca = request.args.get("busca", "")
    db = get_db()
    funcionarios = db.execute(
        "SELECT id, nome, funcao, setor, data_admissao, data_desligamento FROM funcionarios "
        "WHERE nome LIKE ? AND ativo = 0 ORDER BY data_desligamento DESC",
        (f"%{busca}%",),
    ).fetchall()
    return render_template("funcionarios/desligados.html", funcionarios=funcionarios, busca=busca)


@bp.route("/desligados/exportar")
@requer_permissao("FUNCIONÁRIOS", "ver")
def desligados_exportar():
    busca = request.args.get("busca", "")
    db = get_db()
    funcionarios = db.execute(
        "SELECT id, nome, funcao, setor, data_admissao, data_desligamento FROM funcionarios "
        "WHERE nome LIKE ? AND ativo = 0 ORDER BY data_desligamento DESC",
        (f"%{busca}%",),
    ).fetchall()
    colunas = [
        ("id", "ID"), ("nome", "Nome"), ("funcao", "Função"), ("setor", "Setor"),
        ("data_admissao", "Admissão"), ("data_desligamento", "Desligamento"),
    ]
    return gerar_download_excel(funcionarios, colunas, "Desligados", "pessoas_desligadas.xlsx")


@bp.route("/<int:funcionario_id>/desligar", methods=["GET", "POST"])
@requer_permissao("FUNCIONÁRIOS", "editar")
def desligar(funcionario_id):
    db = get_db()
    funcionario = db.execute("SELECT id, nome, ativo FROM funcionarios WHERE id=?", (funcionario_id,)).fetchone()
    if funcionario is None:
        flash("Pessoa não encontrada.", "erro")
        return redirect(url_for("funcionarios.index"))
    if not funcionario["ativo"]:
        flash("Essa pessoa já está desligada.", "erro")
        return redirect(url_for("funcionarios.index"))

    if request.method == "POST":
        data_desligamento = data_iso_para_br(request.form.get("data_desligamento")) or data_hoje_br()
        db.execute(
            "UPDATE funcionarios SET ativo=0, data_desligamento=? WHERE id=?",
            (data_desligamento, funcionario_id),
        )
        # Fecha o vínculo aberto (o período de admissão atual) — é o que
        # permite separar as entregas desse período das de uma readmissão
        # futura na hora de gerar a Ficha de EPI.
        db.execute(
            "UPDATE vinculos SET data_desligamento=? WHERE funcionario_id=? AND data_desligamento IS NULL",
            (data_desligamento, funcionario_id),
        )
        # Dado biométrico sensível (LGPD) — não há mais base pra retê-lo
        # depois do desligamento, apaga junto.
        db.execute("DELETE FROM biometrias WHERE funcionario_id=?", (funcionario_id,))
        db.execute("DELETE FROM rostos WHERE funcionario_id=?", (funcionario_id,))
        db.commit()
        auditoria.registrar(
            "funcionario_desligado", detalhe=f"{funcionario['nome']} em {data_desligamento}",
            usuario_id=current_user.id, login=current_user.login,
        )
        flash(f"'{funcionario['nome']}' foi desligado.", "sucesso")
        return redirect(url_for("funcionarios.index"))

    return render_template(
        "funcionarios/desligar.html", funcionario=funcionario, data_hoje_iso=data_br_para_iso(data_hoje_br())
    )


@bp.route("/<int:funcionario_id>/biometria", methods=["GET", "POST"])
@requer_permissao("FUNCIONÁRIOS", "editar")
def biometria(funcionario_id):
    """Cadastro da digital do funcionário (leitor USB Control iD), usada pra
    identificação automática no Lançamento. A captura em si acontece no
    navegador, via JS que fala com a ponte local instalada no PC que tem o
    leitor plugado (ver ponte_biometria/) — esta view só recebe o template já
    pronto (texto opaco em base64, formato proprietário do SDK) e grava."""
    db = get_db()
    funcionario = db.execute("SELECT id, nome FROM funcionarios WHERE id=?", (funcionario_id,)).fetchone()
    if funcionario is None:
        flash("Pessoa não encontrada.", "erro")
        return redirect(url_for("funcionarios.index"))

    if request.method == "POST":
        template = (request.form.get("template") or "").strip()
        planta = (request.form.get("planta_cadastro") or "").strip()

        if not request.form.get("consentimento"):
            flash("É necessário confirmar o consentimento da pessoa para cadastrar a digital.", "erro")
            return redirect(url_for("funcionarios.biometria", funcionario_id=funcionario_id))
        if not template:
            flash("Nenhuma leitura de digital foi capturada. Tente novamente.", "erro")
            return redirect(url_for("funcionarios.biometria", funcionario_id=funcionario_id))

        agora = datetime.now().strftime("%d/%m/%Y %H:%M")
        db.execute(
            "INSERT INTO biometrias (funcionario_id, template, planta_cadastro, data_cadastro, consentimento_data) "
            "VALUES (?,?,?,?,?) "
            "ON CONFLICT(funcionario_id) DO UPDATE SET "
            "template=excluded.template, planta_cadastro=excluded.planta_cadastro, "
            "data_cadastro=excluded.data_cadastro, consentimento_data=excluded.consentimento_data",
            (funcionario_id, template, planta, agora, agora),
        )
        db.commit()
        auditoria.registrar(
            "biometria_cadastrada", detalhe=funcionario["nome"],
            usuario_id=current_user.id, login=current_user.login,
        )
        flash(f"Digital de '{funcionario['nome']}' cadastrada com sucesso.", "sucesso")
        return redirect(url_for("funcionarios.index"))

    cadastro = db.execute(
        "SELECT data_cadastro, planta_cadastro FROM biometrias WHERE funcionario_id=?", (funcionario_id,)
    ).fetchone()
    return render_template(
        "funcionarios/biometria.html", funcionario=funcionario, cadastro=cadastro, plantas=PLANTAS
    )


@bp.route("/<int:funcionario_id>/biometria/remover", methods=["POST"])
@requer_permissao("FUNCIONÁRIOS", "editar")
def biometria_remover(funcionario_id):
    db = get_db()
    funcionario = db.execute("SELECT id, nome FROM funcionarios WHERE id=?", (funcionario_id,)).fetchone()
    if funcionario is None:
        flash("Pessoa não encontrada.", "erro")
        return redirect(url_for("funcionarios.index"))

    db.execute("DELETE FROM biometrias WHERE funcionario_id=?", (funcionario_id,))
    db.commit()
    auditoria.registrar(
        "biometria_removida", detalhe=funcionario["nome"],
        usuario_id=current_user.id, login=current_user.login,
    )
    flash(f"Digital de '{funcionario['nome']}' removida.", "sucesso")
    return redirect(url_for("funcionarios.index"))


@bp.route("/<int:funcionario_id>/rosto", methods=["GET", "POST"])
@requer_permissao("FUNCIONÁRIOS", "editar")
def rosto(funcionario_id):
    """Cadastro do rosto do funcionário pra identificação automática no
    Lançamento. A câmera, a detecção e a extração do descritor facial
    (vetor de 128 números que representa o rosto) acontecem no navegador
    via face-api.js (epi/static/js/rosto.js) — esta view só recebe o
    descritor já pronto e a foto de referência (opcional) e grava."""
    db = get_db()
    funcionario = db.execute("SELECT id, nome FROM funcionarios WHERE id=?", (funcionario_id,)).fetchone()
    if funcionario is None:
        flash("Pessoa não encontrada.", "erro")
        return redirect(url_for("funcionarios.index"))

    if request.method == "POST":
        descritor = (request.form.get("descritor") or "").strip()
        foto = (request.form.get("foto") or "").strip() or None

        if not request.form.get("consentimento"):
            flash("É necessário confirmar o consentimento da pessoa para cadastrar o rosto.", "erro")
            return redirect(url_for("funcionarios.rosto", funcionario_id=funcionario_id))
        if not descritor:
            flash("Nenhum rosto foi capturado. Tente novamente.", "erro")
            return redirect(url_for("funcionarios.rosto", funcionario_id=funcionario_id))

        agora = datetime.now().strftime("%d/%m/%Y %H:%M")
        db.execute(
            "INSERT INTO rostos (funcionario_id, descritor, foto, data_cadastro, consentimento_data) "
            "VALUES (?,?,?,?,?) "
            "ON CONFLICT(funcionario_id) DO UPDATE SET "
            "descritor=excluded.descritor, foto=excluded.foto, "
            "data_cadastro=excluded.data_cadastro, consentimento_data=excluded.consentimento_data",
            (funcionario_id, descritor, foto, agora, agora),
        )
        db.commit()
        auditoria.registrar(
            "rosto_cadastrado", detalhe=funcionario["nome"],
            usuario_id=current_user.id, login=current_user.login,
        )
        flash(f"Rosto de '{funcionario['nome']}' cadastrado com sucesso.", "sucesso")
        return redirect(url_for("funcionarios.index"))

    cadastro = db.execute(
        "SELECT foto, data_cadastro FROM rostos WHERE funcionario_id=?", (funcionario_id,)
    ).fetchone()
    return render_template("funcionarios/rosto.html", funcionario=funcionario, cadastro=cadastro)


@bp.route("/<int:funcionario_id>/rosto/remover", methods=["POST"])
@requer_permissao("FUNCIONÁRIOS", "editar")
def rosto_remover(funcionario_id):
    db = get_db()
    funcionario = db.execute("SELECT id, nome FROM funcionarios WHERE id=?", (funcionario_id,)).fetchone()
    if funcionario is None:
        flash("Pessoa não encontrada.", "erro")
        return redirect(url_for("funcionarios.index"))

    db.execute("DELETE FROM rostos WHERE funcionario_id=?", (funcionario_id,))
    db.commit()
    auditoria.registrar(
        "rosto_removido", detalhe=funcionario["nome"],
        usuario_id=current_user.id, login=current_user.login,
    )
    flash(f"Rosto de '{funcionario['nome']}' removido.", "sucesso")
    return redirect(url_for("funcionarios.index"))


@bp.route("/<int:funcionario_id>/assinatura", methods=["GET", "POST"])
@requer_permissao("FUNCIONÁRIOS", "editar")
def assinatura(funcionario_id):
    """Coleta da assinatura do funcionário — direto na sessão logada de
    quem está com o EPI em mãos (RH/administrador), tipicamente pelo
    celular: abre esta tela, entrega o aparelho pro funcionário assinar no
    campo de desenho, e confirma. Fica salva e é reaproveitada em toda
    Ficha de EPI impressa depois (ver epi/pdf.py)."""
    db = get_db()
    funcionario = db.execute("SELECT id, nome, ativo FROM funcionarios WHERE id=?", (funcionario_id,)).fetchone()
    if funcionario is None:
        flash("Pessoa não encontrada.", "erro")
        return redirect(url_for("funcionarios.index"))

    if request.method == "POST":
        imagem = (request.form.get("imagem") or "").strip()
        if not imagem.startswith("data:image/png;base64,"):
            flash("Não foi possível capturar a assinatura. Tente novamente.", "erro")
            return redirect(url_for("funcionarios.assinatura", funcionario_id=funcionario_id))

        agora = datetime.now().strftime("%d/%m/%Y %H:%M")
        db.execute(
            "INSERT INTO assinaturas (funcionario_id, imagem, data_assinatura) VALUES (?,?,?) "
            "ON CONFLICT(funcionario_id) DO UPDATE SET imagem=excluded.imagem, data_assinatura=excluded.data_assinatura",
            (funcionario_id, imagem, agora),
        )
        db.commit()
        auditoria.registrar(
            "assinatura_coletada", detalhe=funcionario["nome"],
            usuario_id=current_user.id, login=current_user.login,
        )
        flash(f"Assinatura de '{funcionario['nome']}' salva com sucesso.", "sucesso")
        return redirect(url_for("funcionarios.index"))

    assinatura_atual = db.execute(
        "SELECT data_assinatura FROM assinaturas WHERE funcionario_id=?", (funcionario_id,)
    ).fetchone()
    return render_template(
        "funcionarios/assinatura.html", funcionario=funcionario, assinatura_atual=assinatura_atual,
    )


@bp.route("/<int:funcionario_id>/assinatura/remover", methods=["POST"])
@requer_permissao("FUNCIONÁRIOS", "editar")
def assinatura_remover(funcionario_id):
    db = get_db()
    funcionario = db.execute("SELECT id, nome FROM funcionarios WHERE id=?", (funcionario_id,)).fetchone()
    if funcionario is None:
        flash("Pessoa não encontrada.", "erro")
        return redirect(url_for("funcionarios.index"))

    db.execute("DELETE FROM assinaturas WHERE funcionario_id=?", (funcionario_id,))
    db.commit()
    auditoria.registrar(
        "assinatura_removida", detalhe=funcionario["nome"],
        usuario_id=current_user.id, login=current_user.login,
    )
    flash(f"Assinatura de '{funcionario['nome']}' removida.", "sucesso")
    return redirect(url_for("funcionarios.index"))


def _duracao_vinculo(vinculo):
    """Tempo que a pessoa ficou na empresa naquele período, em texto curto
    ("1 ano e 3 meses"). Devolve None quando não dá pra calcular — vínculo
    ainda aberto, ou cadastro antigo importado do desktop sem data de
    admissão: a tela mostra "-" em vez de inventar um número."""
    inicio = parse_data_br(vinculo["data_admissao"])
    fim = parse_data_br(vinculo["data_desligamento"]) if vinculo["data_desligamento"] else None
    if inicio is None or fim is None:
        return None
    dias = (fim - inicio).days
    if dias < 0:
        return None  # desligamento antes da admissão: dado inconsistente, não arredonda pra "0 dias"
    if dias < 31:
        return f"{dias} dia{'s' if dias != 1 else ''}"
    meses = dias // 30
    if meses < 12:
        return f"{meses} {'meses' if meses != 1 else 'mês'}"
    anos, resto_meses = divmod(meses, 12)
    texto = f"{anos} ano{'s' if anos != 1 else ''}"
    if resto_meses:
        texto += f" e {resto_meses} {'meses' if resto_meses != 1 else 'mês'}"
    return texto


def _vinculos_do_funcionario(db, funcionario_id):
    """Passagens da pessoa pela empresa, da mais recente pra mais antiga."""
    vinculos = [
        dict(linha)
        for linha in db.execute(
            "SELECT data_admissao, data_desligamento FROM vinculos WHERE funcionario_id=?",
            (funcionario_id,),
        ).fetchall()
    ]
    # Ordena por data real — "ORDER BY data_admissao" no SQL compararia o
    # texto dd/mm/aaaa como string, que não é cronológico (mesmo motivo do
    # sort em fichas.index()).
    vinculos.sort(key=lambda v: parse_data_br(v["data_admissao"]) or datetime.min, reverse=True)
    for vinculo in vinculos:
        vinculo["duracao"] = _duracao_vinculo(vinculo)
    return vinculos


def _cadastro_informado(cadastro_id):
    """Dados da digital a vincular. Devolve (cadastro, erro).

    Duas origens, nesta ordem:
      1. O que a ESTAÇÃO mandou no formulário (lido da ponte pelo navegador).
         É o caminho de produção: o servidor roda numa VM e não enxerga o
         cadastros.json, que fica na estação ao lado do leitor.
      2. O arquivo local, quando o servidor está na mesma máquina (o caso
         de desenvolvimento, e o que funcionava até aqui).
    """
    template = (request.form.get("template") or "").strip()
    if template:
        erro = idbio.validar_template(template)
        if erro:
            return None, erro
        try:
            qualidade = int(request.form.get("qualidade"))
        except (TypeError, ValueError):
            qualidade = None
        return {
            "cadastro_id": cadastro_id,
            "nome": (request.form.get("nome_no_idbio") or "").strip() or f"#{cadastro_id}",
            "template": template,
            "qualidade": qualidade,
        }, None

    try:
        cadastros = {c["cadastro_id"]: c for c in idbio.ler_cadastros()}
    except idbio.CadastroIndisponivel as erro:
        return None, str(erro)
    cadastro = cadastros.get(cadastro_id)
    if cadastro is None:
        return None, "Essa digital não está mais no cadastro do IdBioTeste."
    return cadastro, None


@bp.route("/biometria", methods=["GET", "POST"])
@requer_permissao("FUNCIONÁRIOS", "ver")
def biometria_vinculos():
    """Liga cada digital cadastrada no IdBioTeste a um funcionário daqui.

    O IdBioTeste é um app separado, compilado, sem interface de rede — a
    única coisa que dá pra fazer com ele é ler o `cadastros.json` que ele
    grava. E os dois sistemas têm cadastros de pessoas independentes, sem
    chave comum, então a ligação é feita aqui, uma vez por pessoa.

    Deliberadamente manual: casar "leo" com "LEONARDO DE OLIVEIRA BRITO" por
    semelhança de nome é o tipo de palpite que, errado, faz o sistema dizer
    que outra pessoa recebeu o EPI.
    """
    db = get_db()
    # O servidor TENTA ler o arquivo (vale quando ele roda na mesma máquina),
    # mas não depende disso: em produção quem lê é a ponte, na estação, e a
    # lista chega pelo navegador — ver o script da tela.
    info = idbio.info_arquivo()
    erro_leitura = None
    cadastros = []
    origem = "servidor"

    # A lista pode chegar DA ESTAÇÃO: o navegador lê a ponte e posta aqui.
    # É o caminho de produção — o servidor roda numa VM e não enxerga o
    # cadastros.json, que fica na máquina do almoxarifado junto do leitor.
    enviados = (request.form.get("cadastros_json") or "").strip() if request.method == "POST" else ""
    if enviados:
        cadastros, erro_leitura = idbio.cadastros_recebidos(enviados)
        cadastros = cadastros or []
        origem = "estação"
    else:
        try:
            cadastros = idbio.ler_cadastros()
        except idbio.CadastroIndisponivel as erro:
            erro_leitura = str(erro)

    vinculos = idbio.vinculos_por_cadastro(db)
    for cadastro in cadastros:
        vinculo = vinculos.get(cadastro["cadastro_id"])
        cadastro["vinculo"] = vinculo
        # "desatualizado" = a pessoa recadastrou o dedo no IdBioTeste e a
        # cópia do servidor ainda é a digital antiga.
        cadastro["desatualizado"] = bool(
            vinculo and vinculo["template"] and vinculo["template"] != cadastro["template"]
        )

    # Vínculos cuja digital sumiu do arquivo do IdBioTeste (apagada lá). O
    # servidor ainda identifica por eles, usando a cópia — então a tela
    # precisa mostrá-los, senão viram identificação invisível.
    ids_no_arquivo = {c["cadastro_id"] for c in cadastros}
    orfaos = [
        {"cadastro_id": cid, "vinculo": v}
        for cid, v in vinculos.items() if cid not in ids_no_arquivo
    ]

    # Funcionários ainda sem nenhuma digital ligada — são as opções válidas
    # do seletor. Um funcionário já ligado a outro cadastro não aparece, pra
    # não haver duas digitais apontando pra mesma pessoa.
    ja_ligados = {v["funcionario_id"] for v in vinculos.values()}
    disponiveis = [
        linha for linha in db.execute(
            "SELECT id, nome FROM funcionarios WHERE ativo = 1 ORDER BY nome"
        ).fetchall()
        if linha["id"] not in ja_ligados
    ]

    return render_template(
        "funcionarios/biometria_vinculos.html",
        cadastros=cadastros, info=info, erro_leitura=erro_leitura,
        disponiveis=disponiveis, orfaos=orfaos, origem=origem,
    )


@bp.route("/biometria/<int:cadastro_id>/vincular", methods=["POST"])
@requer_permissao("FUNCIONÁRIOS", "editar")
def biometria_vincular(cadastro_id):
    db = get_db()
    try:
        funcionario_id = int(request.form.get("funcionario_id"))
    except (TypeError, ValueError):
        flash("Selecione a pessoa para vincular.", "erro")
        return redirect(url_for("funcionarios.biometria_vinculos"))

    funcionario = db.execute(
        "SELECT id, nome FROM funcionarios WHERE id=?", (funcionario_id,)
    ).fetchone()
    if funcionario is None:
        flash("Pessoa não encontrada.", "erro")
        return redirect(url_for("funcionarios.biometria_vinculos"))

    cadastro, erro = _cadastro_informado(cadastro_id)
    if erro:
        flash(erro, "erro")
        return redirect(url_for("funcionarios.biometria_vinculos"))

    agora = datetime.now().strftime("%d/%m/%Y %H:%M")
    try:
        # Grava o TEMPLATE junto: é a cópia que o servidor usa pra
        # identificar. Em produção ele não enxerga o arquivo do IdBioTeste.
        db.execute(
            "INSERT INTO biometria_vinculos (cadastro_id, funcionario_id, nome_no_idbio, "
            "vinculado_em, login, template, qualidade, sincronizado_em) "
            "VALUES (?,?,?,?,?,?,?,?) "
            "ON CONFLICT(cadastro_id) DO UPDATE SET funcionario_id=excluded.funcionario_id, "
            "nome_no_idbio=excluded.nome_no_idbio, vinculado_em=excluded.vinculado_em, "
            "login=excluded.login, template=excluded.template, "
            "qualidade=excluded.qualidade, sincronizado_em=excluded.sincronizado_em",
            (cadastro_id, funcionario_id, cadastro["nome"], agora, current_user.login,
             cadastro["template"], cadastro["qualidade"], agora),
        )
        db.commit()
    except sqlite3.IntegrityError:
        # UNIQUE(funcionario_id): a pessoa já tem outra digital ligada.
        flash(
            f"'{funcionario['nome']}' já está vinculado(a) a outra digital. "
            "Desfaça o vínculo anterior antes de criar este.",
            "erro",
        )
        return redirect(url_for("funcionarios.biometria_vinculos"))

    auditoria.registrar(
        "biometria_vinculada",
        detalhe=f"digital #{cadastro_id} ({cadastro['nome']}) -> {funcionario['nome']}",
        usuario_id=current_user.id, login=current_user.login,
    )
    flash(f"Digital de '{cadastro['nome']}' vinculada a {funcionario['nome']}.", "sucesso")
    return redirect(url_for("funcionarios.biometria_vinculos"))


@bp.route("/biometria/<int:cadastro_id>/ressincronizar", methods=["POST"])
@requer_permissao("FUNCIONÁRIOS", "editar")
def biometria_ressincronizar(cadastro_id):
    """Recopia o template do IdBioTeste pro banco.

    Necessária porque recadastrar o dedo no IdBioTeste gera um template novo,
    e a cópia que o servidor usa continuaria sendo a antiga — a pessoa seria
    comparada contra uma digital que ela já substituiu.
    """
    db = get_db()
    vinculo = db.execute(
        "SELECT v.funcionario_id, f.nome FROM biometria_vinculos v "
        "JOIN funcionarios f ON f.id = v.funcionario_id WHERE v.cadastro_id=?",
        (cadastro_id,),
    ).fetchone()
    if vinculo is None:
        flash("Essa digital não está vinculada a ninguém.", "erro")
        return redirect(url_for("funcionarios.biometria_vinculos"))

    cadastro, erro = _cadastro_informado(cadastro_id)
    if erro:
        flash(erro, "erro")
        return redirect(url_for("funcionarios.biometria_vinculos"))

    idbio.guardar_template(db, cadastro_id, cadastro)
    db.commit()
    auditoria.registrar(
        "biometria_ressincronizada",
        detalhe=f"digital #{cadastro_id} de {vinculo['nome']}",
        usuario_id=current_user.id, login=current_user.login,
    )
    flash(f"Digital de '{vinculo['nome']}' atualizada a partir do IdBioTeste.", "sucesso")
    return redirect(url_for("funcionarios.biometria_vinculos"))


@bp.route("/biometria/<int:cadastro_id>/desvincular", methods=["POST"])
@requer_permissao("FUNCIONÁRIOS", "editar")
def biometria_desvincular(cadastro_id):
    db = get_db()
    linha = db.execute(
        "SELECT v.funcionario_id, f.nome FROM biometria_vinculos v "
        "JOIN funcionarios f ON f.id = v.funcionario_id WHERE v.cadastro_id=?",
        (cadastro_id,),
    ).fetchone()
    if linha is None:
        flash("Esse vínculo não existe.", "erro")
        return redirect(url_for("funcionarios.biometria_vinculos"))

    db.execute("DELETE FROM biometria_vinculos WHERE cadastro_id=?", (cadastro_id,))
    db.commit()
    auditoria.registrar(
        "biometria_desvinculada", detalhe=f"digital #{cadastro_id} de {linha['nome']}",
        usuario_id=current_user.id, login=current_user.login,
    )
    flash(
        f"Vínculo desfeito. A digital continua cadastrada no IdBioTeste — "
        f"só deixou de identificar {linha['nome']} aqui.",
        "sucesso",
    )
    return redirect(url_for("funcionarios.biometria_vinculos"))


@bp.route("/<int:funcionario_id>/pin/redefinir", methods=["POST"])
@requer_permissao("FUNCIONÁRIOS", "editar")
def pin_redefinir(funcionario_id):
    """Apaga o PIN da pessoa pra que ela crie outro na próxima entrega.

    Apagar, e não sortear um PIN temporário pra entregar pra ela: assim
    ninguém — nem quem redefiniu — chega a saber o PIN de ninguém em momento
    algum. É também o caminho pra destravar quem errou o PIN vezes demais e
    ficou bloqueado.
    """
    db = get_db()
    funcionario = db.execute("SELECT id, nome FROM funcionarios WHERE id=?", (funcionario_id,)).fetchone()
    if funcionario is None:
        flash("Pessoa não encontrada.", "erro")
        return redirect(url_for("funcionarios.index"))

    if pins.limpar(db, funcionario_id):
        db.commit()
        auditoria.registrar(
            "pin_redefinido", detalhe=funcionario["nome"],
            usuario_id=current_user.id, login=current_user.login,
        )
        flash(
            f"PIN de '{funcionario['nome']}' apagado. "
            "Na próxima entrega, a própria pessoa cria um PIN novo no balcão.",
            "sucesso",
        )
    else:
        flash(f"'{funcionario['nome']}' ainda não tinha PIN cadastrado.", "erro")

    return redirect(url_for("funcionarios.index", busca=request.args.get("busca", "")))


@bp.route("/<int:funcionario_id>/reativar", methods=["GET", "POST"])
@requer_permissao("FUNCIONÁRIOS", "editar")
def reativar(funcionario_id):
    """Readmissão: pede uma NOVA data de admissão em vez de simplesmente
    reaproveitar a antiga — cada passagem pela empresa vira um vínculo
    separado (tabela vinculos), o que mantém a data de admissão correta na
    listagem e permite gerar uma Ficha de EPI só com as entregas do período
    atual, sem misturar com entregas de antes do desligamento anterior."""
    db = get_db()
    funcionario = db.execute("SELECT id, nome, ativo FROM funcionarios WHERE id=?", (funcionario_id,)).fetchone()
    if funcionario is None:
        flash("Pessoa não encontrada.", "erro")
        return redirect(url_for("funcionarios.desligados"))
    if funcionario["ativo"]:
        flash("Essa pessoa já está ativa.", "erro")
        return redirect(url_for("funcionarios.desligados"))

    if request.method == "POST":
        data_admissao = data_iso_para_br(request.form.get("data_admissao")) or data_hoje_br()
        db.execute(
            "UPDATE funcionarios SET ativo=1, data_admissao=?, data_desligamento=NULL WHERE id=?",
            (data_admissao, funcionario_id),
        )
        db.execute(
            "INSERT INTO vinculos (funcionario_id, data_admissao, data_desligamento) VALUES (?,?,NULL)",
            (funcionario_id, data_admissao),
        )
        db.commit()
        auditoria.registrar(
            "funcionario_reativado", detalhe=f"{funcionario['nome']} em {data_admissao}",
            usuario_id=current_user.id, login=current_user.login,
        )
        flash(f"'{funcionario['nome']}' foi readmitido(a) em {data_admissao}.", "sucesso")
        return redirect(url_for("funcionarios.desligados"))

    # Histórico de passagens consultável na própria tela: quem readmite
    # precisa ver as admissões/desligamentos anteriores pra escolher a data
    # nova, sem ter que sair daqui e ir conferir em Fichas ou no Excel.
    return render_template(
        "funcionarios/reativar.html",
        funcionario=funcionario,
        data_hoje_iso=data_br_para_iso(data_hoje_br()),
        vinculos=_vinculos_do_funcionario(db, funcionario_id),
    )


def _plantas_visiveis_em_historico():
    """Plantas cujos lançamentos este usuário pode ver. None = sem restrição
    (admin).

    A tela de histórico por pessoa mora no módulo FUNCIONÁRIOS, que é global
    (sem planta), mas o dado que ela mostra é entrega de EPI — e quem manda em
    entrega é o módulo HISTÓRICO, planta a planta. Sem esse recorte, alguém
    vinculado só à Matriz leria as entregas das Filiais só abrindo a ficha da
    pessoa, contornando o filtro que historico.index() aplica.
    """
    if current_user.is_admin:
        return None
    return current_user.plantas_atribuidas("HISTÓRICO", "ver")


def _entregas_do_funcionario(db, nome, plantas_permitidas):
    """Tudo que a pessoa retirou, da retirada mais recente pra mais antiga.

    O vínculo entre entrega e pessoa é pelo NOME (entregas.funcionario é
    texto, herança do sistema desktop), não pelo id — por isso a edição de
    cadastro renomeia as entregas junto (ver funcionarios.editar).
    """
    query = (
        "SELECT id, data, epi_nome, ca, qtd_entregue, tamanho, planta, setor, "
        "confirmado_por, lancado_por, lancado_em FROM entregas WHERE funcionario = ?"
    )
    params = [nome]
    if plantas_permitidas is not None:
        if not plantas_permitidas:
            query += " AND 0"
        else:
            query += " AND planta IN ({})".format(",".join("?" for _ in plantas_permitidas))
            params.extend(plantas_permitidas)
    entregas = [dict(linha) for linha in db.execute(query, params).fetchall()]
    # Ordena por data real: "ORDER BY data" compararia dd/mm/aaaa como texto.
    entregas.sort(key=lambda e: (parse_data_br(e["data"]) or datetime.min, e["id"]), reverse=True)
    return entregas


def _agrupar_entregas_por_vinculo(entregas, vinculos):
    """Separa as entregas por passagem da pessoa pela empresa.

    Devolve (grupos, avulsas). Cada grupo é {"vinculo":..., "entregas":[...]}.
    "avulsas" são as entregas que não caem em nenhum período: entrega com data
    ilegível, entrega anterior à admissão mais antiga registrada, ou cadastro
    importado do desktop que nunca teve vínculo nenhum. Elas aparecem numa
    seção própria em vez de serem escondidas — sumir com lançamento de EPI de
    uma tela que existe justamente pra auditar entrega seria pior do que
    mostrá-lo sem período.
    """
    grupos = [{"vinculo": vinculo, "entregas": []} for vinculo in vinculos]
    avulsas = []
    for entrega in entregas:
        data = parse_data_br(entrega["data"])
        destino = None
        if data is not None:
            # `vinculos` vem do mais recente pro mais antigo, então quando dois
            # períodos se sobrepõem (dado inconsistente que já apareceu em
            # teste) a entrega fica na passagem mais recente que a comporta.
            for grupo in grupos:
                inicio = parse_data_br(grupo["vinculo"]["data_admissao"])
                fim = (
                    parse_data_br(grupo["vinculo"]["data_desligamento"])
                    if grupo["vinculo"]["data_desligamento"]
                    else None
                )
                if inicio is not None and data >= inicio and (fim is None or data <= fim):
                    destino = grupo
                    break
        if destino is None:
            avulsas.append(entrega)
        else:
            destino["entregas"].append(entrega)
    return grupos, avulsas


def _resumo_entregas(entregas):
    """Números do topo da tela. `None` em "ultima" quando não há entrega."""
    total_itens = sum((e["qtd_entregue"] or 0) for e in entregas)
    return {
        "lancamentos": len(entregas),
        "itens": total_itens,
        "ultima": entregas[0]["data"] if entregas else None,
    }


def _carregar_historico(db, funcionario_id):
    """Dados da tela de histórico. Devolve None se a pessoa não existe."""
    funcionario = db.execute(
        "SELECT id, nome, funcao, setor, data_admissao, data_desligamento, ativo "
        "FROM funcionarios WHERE id=?",
        (funcionario_id,),
    ).fetchone()
    if funcionario is None:
        return None
    plantas_permitidas = _plantas_visiveis_em_historico()
    entregas = _entregas_do_funcionario(db, funcionario["nome"], plantas_permitidas)
    vinculos = _vinculos_do_funcionario(db, funcionario_id)
    for vinculo in vinculos:
        # Versão ISO das datas só pro botão "Gerar ficha PDF" de cada período,
        # que posta pro módulo Fichas e lá os campos são <input type="date">.
        vinculo["admissao_iso"] = data_br_para_iso(vinculo["data_admissao"]) if vinculo["data_admissao"] else ""
        vinculo["desligamento_iso"] = (
            data_br_para_iso(vinculo["data_desligamento"]) if vinculo["data_desligamento"] else ""
        )
    grupos, avulsas = _agrupar_entregas_por_vinculo(entregas, vinculos)
    return {
        "funcionario": funcionario,
        "entregas": entregas,
        "grupos": grupos,
        "avulsas": avulsas,
        "resumo": _resumo_entregas(entregas),
        # Vazio e sem permissão nenhuma é diferente de vazio por não ter
        # retirado nada — a tela avisa qual dos dois é.
        "sem_planta_visivel": plantas_permitidas is not None and not plantas_permitidas,
    }


@bp.route("/<int:funcionario_id>/historico")
@requer_permissao("FUNCIONÁRIOS", "ver")
def historico(funcionario_id):
    """Tudo que uma pessoa retirou, separado por passagem pela empresa.

    Existe porque consultar isso em HISTÓRICO exige saber filtrar por nome e
    mistura todo mundo, e porque a Ficha de EPI é um PDF pra assinar, não uma
    tela de consulta. Vale principalmente pra quem já foi desligado: a lista
    de Desligados não dava nenhum caminho pros EPIs daquela pessoa.
    """
    db = get_db()
    dados = _carregar_historico(db, funcionario_id)
    if dados is None:
        flash("Pessoa não encontrada.", "erro")
        return redirect(url_for("funcionarios.index"))
    return render_template("funcionarios/historico.html", **dados)


@bp.route("/<int:funcionario_id>/historico/exportar")
@requer_permissao("FUNCIONÁRIOS", "ver")
def historico_exportar(funcionario_id):
    db = get_db()
    dados = _carregar_historico(db, funcionario_id)
    if dados is None:
        flash("Pessoa não encontrada.", "erro")
        return redirect(url_for("funcionarios.index"))
    colunas = [
        ("data", "Data"), ("epi_nome", "EPI"), ("ca", "CA"),
        ("qtd_entregue", "Qtd"), ("tamanho", "Tamanho"),
        ("planta", "Planta"), ("setor", "Setor"),
        ("confirmado_por", "Confirmação"), ("lancado_por", "Lançado por"),
        ("lancado_em", "Lançado em"),
    ]
    arquivo = "historico_{}.xlsx".format(
        "".join(c if c.isalnum() else "_" for c in dados["funcionario"]["nome"]).strip("_").lower()
    )
    return gerar_download_excel(dados["entregas"], colunas, "Histórico", arquivo)
