"""Lançamento de EPI — tela de uso diário (bipar/lançar entrega pro funcionário,
baixando o estoque da planta escolhida). Porta setup_lancamento/registrar_entrega
do sistema desktop (sistema_epi.py linhas 208-283 e 652-705), com a diferença de
que a "caixa de log" do desktop (textbox só-de-sessão) vira aqui uma consulta às
últimas entregas gravadas na planta, direto do banco — dá o mesmo feedback visual
imediato, mas sobrevive a um F5/nova aba.

Permissão por planta: cada usuário só vê/lança nas plantas às quais foi
vinculado (current_user.plantas_atribuidas) — checagem reforçada dentro da
view com checar_permissao_planta, nunca só pelo dropdown escondido no
template (a mesma regra usada em todos os outros módulos ligados a planta)."""
import json
import uuid
from datetime import datetime

from flask import Blueprint, current_app, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user

from .. import assinatura_ponte, auditoria, ca as ca_epi, idbio, pins, verificacao_digital
from ..decorators import checar_permissao_planta, requer_permissao
from ..db import get_db
from ..utils import data_br_para_iso, data_hoje_br, data_iso_para_br

bp = Blueprint("lancamento", __name__)


def _montar_epis_busca(db, planta):
    """{'Nome - Tam X - CA Y': codigo_barras}, igual ao atualizar_lista_epis_combo
    do desktop (rótulo único mesmo se nome/CA/tamanho coincidirem)."""
    linhas = db.execute(
        "SELECT codigo_barras, nome, ca, tamanho FROM epis WHERE planta = ? ORDER BY nome",
        (planta,),
    ).fetchall()
    mapa = {}
    for row in linhas:
        partes = [row["nome"]]
        if row["tamanho"]:
            partes.append(f"Tam {row['tamanho']}")
        if row["ca"]:
            partes.append(f"CA {row['ca']}")
        label = " - ".join(partes)
        if label in mapa:
            label = f"{label} [{row['codigo_barras']}]"
        mapa[label] = row["codigo_barras"]
    return mapa


@bp.route("/")
@requer_permissao("LANÇAMENTO", "ver")
def index():
    plantas_permitidas = current_user.plantas_atribuidas("LANÇAMENTO", "ver")
    planta = request.args.get("planta") or (plantas_permitidas[0] if plantas_permitidas else None)
    checar_permissao_planta(planta, "LANÇAMENTO", "ver")

    db = get_db()

    entregas = db.execute(
        "SELECT data, funcionario, setor, epi_nome, ca, tamanho, qtd_entregue, confirmado_por, "
        "lancado_por, lancado_em FROM entregas WHERE planta = ? ORDER BY id DESC LIMIT 15",
        (planta,),
    ).fetchall()

    funcionarios = db.execute("SELECT nome, setor FROM funcionarios WHERE ativo = 1 ORDER BY nome").fetchall()
    funcionarios_setor = {f["nome"]: f["setor"] or "" for f in funcionarios}

    epis_busca = _montar_epis_busca(db, planta)

    return render_template(
        "lancamento/index.html",
        planta=planta,
        plantas=plantas_permitidas,
        entregas=entregas,
        funcionarios_setor=funcionarios_setor,
        epis_busca=epis_busca,
        data_hoje_iso=data_br_para_iso(data_hoje_br()),
        tamanho_pin=pins.TAMANHO_PIN,
        modo_confirmacao=current_app.config.get("CONFIRMACAO_ENTREGA", "pin"),
    )


@bp.route("/biometrias")
@requer_permissao("LANÇAMENTO", "editar")
def biometrias():
    """Candidatos pra identificação por digital nesta tela — devolvido só
    quando a estação pede (não embutido no HTML da página), já que é dado
    biométrico sensível (LGPD). Consumido pela ponte local (ponte_biometria/)
    via JS: o navegador busca essa lista autenticado, entrega pra ponte
    comparar contra a leitura ao vivo do leitor, e o SDK nunca vê o banco
    diretamente.

    Os templates vêm do IdBioTeste (app .NET separado, dono da biometria),
    não mais da tabela `biometrias` daqui — que nunca chegou a receber
    nenhum registro. O FORMATO da resposta é o mesmo de antes de propósito:
    assim a ponte e o biometria.js não precisaram mudar em nada.

    Arquivo ausente ou ilegível devolve lista vazia, não erro: a tela de
    Lançamento inteira não pode parar de funcionar porque o outro sistema
    não está instalado nesta estação.
    """
    db = get_db()
    try:
        candidatos = idbio.candidatos_para_identificacao(db)
    except idbio.CadastroIndisponivel as erro:
        current_app.logger.info("Identificação por digital indisponível: %s", erro)
        return jsonify([])
    return jsonify([
        {
            "funcionario_id": c["funcionario_id"],
            "nome": c["nome"],
            "setor": c["setor"],
            "template": c["template"],
        }
        for c in candidatos
    ])


@bp.route("/rostos")
@requer_permissao("LANÇAMENTO", "editar")
def rostos():
    """Candidatos pra identificação por rosto — mesmo raciocínio de
    biometrias(): só devolvido quando a tela pede (a comparação em si
    acontece no navegador, via face-api.js), nunca embutido no HTML. O
    descritor é decodificado aqui (guardado como texto JSON no banco) pra
    já chegar como array de verdade na resposta, sem o cliente precisar
    fazer um segundo JSON.parse em cima de uma string."""
    db = get_db()
    linhas = db.execute(
        "SELECT r.funcionario_id, f.nome, f.setor, r.descritor "
        "FROM rostos r JOIN funcionarios f ON f.id = r.funcionario_id "
        "WHERE f.ativo = 1"
    ).fetchall()
    resultado = []
    for row in linhas:
        item = dict(row)
        try:
            item["descritor"] = json.loads(item["descritor"])
        except (TypeError, ValueError):
            continue  # descritor corrompido — não deveria acontecer, mas nao trava a tela por causa de 1 registro
        resultado.append(item)
    return jsonify(resultado)


@bp.route("/situacao-pin")
@requer_permissao("LANÇAMENTO", "editar")
def situacao_pin():
    """Diz se a pessoa selecionada já tem PIN, pra tela saber se abre a caixa
    de "digite seu PIN" ou a de "crie seu PIN" — sem isso, quem ainda não tem
    PIN só descobriria depois de tentar lançar e levar um erro.

    Devolve só a situação, nunca o hash. Informar que fulano ainda não criou
    PIN não ajuda ninguém a adivinhar PIN nenhum, e a rota já exige estar
    logado com permissão de lançar."""
    nome = (request.args.get("funcionario") or "").strip()
    db = get_db()
    funcionario = db.execute(
        "SELECT id, ativo FROM funcionarios WHERE nome = ?", (nome,)
    ).fetchone()
    if funcionario is None:
        return jsonify({"situacao": "nao_cadastrado"})
    if not funcionario["ativo"]:
        return jsonify({"situacao": "desligado"})
    modo, _ = _modo_confirmacao(db, funcionario["id"])
    return jsonify({
        "situacao": pins.situacao(db, funcionario["id"]),
        "tamanho_pin": pins.TAMANHO_PIN,
        "modo": modo,
    })


def _template_cadastrado(db, funcionario_id):
    """Template da digital vinculada a esta pessoa, ou None se ela ainda não
    tem digital cadastrada no IdBioTeste."""
    # Do BANCO, nao do arquivo: em producao o servidor nao enxerga a pasta
    # do IdBioTeste, que fica na estacao do almoxarifado.
    return idbio.template_do_funcionario(db, funcionario_id)


def _modo_confirmacao(db, funcionario_id):
    """"digital" ou "pin" para ESTA pessoa. O modo geral vem da configuração,
    mas quem não tem digital vinculada confirma por PIN de qualquer jeito —
    do contrário, ligar o modo digital deixaria sem receber EPI todo mundo
    que ainda não foi cadastrado no IdBioTeste."""
    if current_app.config.get("CONFIRMACAO_ENTREGA") != "digital":
        return "pin", None
    template = _template_cadastrado(db, funcionario_id)
    if not template:
        return "pin", None
    return "digital", template


LIMITE_ITENS_RETIRADA = 50
LIMITE_QTD_ITEM = 999


def _ler_itens_do_form():
    """Lê o carrinho enviado pela tela. Devolve (itens, erro).

    `itens` é uma lista de {"barcode": str, "qtd": int}. Aceita dois formatos:
    o carrinho novo (campo "itens", JSON) e o antigo de um item só
    ("scanner" + "quantidade") — manter os dois significa que um POST velho,
    um favorito antigo ou um teste anterior continuam funcionando, em vez de
    falharem de um jeito confuso.
    """
    bruto = (request.form.get("itens") or "").strip()
    if not bruto:
        barcode = (request.form.get("scanner") or "").strip()
        if not barcode:
            return None, "Bipe, digite o código de barras ou busque o EPI pelo nome."
        quantidade = request.form.get("quantidade")
        try:
            qtd = int(quantidade) if quantidade is not None else 1
        except (TypeError, ValueError):
            return None, "Quantidade inválida. Informe um número inteiro maior que zero."
        if qtd <= 0 or qtd > LIMITE_QTD_ITEM:
            return None, f"Quantidade precisa ficar entre 1 e {LIMITE_QTD_ITEM}."
        return [{"barcode": barcode, "qtd": qtd}], None

    try:
        crus = json.loads(bruto)
    except ValueError:
        return None, "Não consegui ler a lista de itens. Monte a retirada de novo."
    if not isinstance(crus, list) or not crus:
        return None, "Adicione pelo menos um EPI à retirada."
    if len(crus) > LIMITE_ITENS_RETIRADA:
        return None, f"Uma retirada aceita no máximo {LIMITE_ITENS_RETIRADA} itens diferentes."

    itens = []
    for cru in crus:
        if not isinstance(cru, dict):
            return None, "Lista de itens em formato inesperado. Monte a retirada de novo."
        barcode = str(cru.get("barcode") or "").strip()
        if not barcode:
            return None, "Há um item sem código de barras na lista."
        try:
            qtd = int(cru.get("qtd"))
        except (TypeError, ValueError):
            return None, "Quantidade inválida em um dos itens. Use números inteiros."
        if qtd <= 0 or qtd > LIMITE_QTD_ITEM:
            return None, f"Quantidade de cada item precisa ficar entre 1 e {LIMITE_QTD_ITEM}."
        itens.append({"barcode": barcode, "qtd": qtd})
    return itens, None


def _juntar_por_codigo(itens):
    """Soma as quantidades do mesmo código. A tela já evita linha repetida,
    mas sem isso dois itens iguais passariam por duas checagens de saldo
    independentes e as duas aprovariam metade do estoque necessário."""
    somados = {}
    ordem = []
    for item in itens:
        if item["barcode"] not in somados:
            somados[item["barcode"]] = 0
            ordem.append(item["barcode"])
        somados[item["barcode"]] += item["qtd"]
    return [{"barcode": b, "qtd": somados[b]} for b in ordem]


def _conferir_itens(db, itens, planta):
    """Confere TODOS os itens antes de gravar qualquer um. Devolve
    (resolvidos, erro).

    Tudo ou nada, por decisão do usuário (17/11/2026): o PIN que a pessoa
    digita confirma exatamente a lista que ela viu na tela. Gravar só parte
    dela faria a ficha registrar um recebimento diferente do que foi
    confirmado — e a ficha é prova de recebimento, não resumo aproximado.
    """
    resolvidos = []
    for item in itens:
        epi = db.execute(
            "SELECT nome, estoque, ca, tamanho, vencimento_ca FROM epis "
            "WHERE codigo_barras = ? AND planta = ?",
            (item["barcode"], planta),
        ).fetchone()
        if not epi:
            return None, (
                f"Nenhum EPI cadastrado com o código '{item['barcode']}' na planta "
                f"'{planta}'. Nada foi lançado — tire esse item da lista e confirme de novo."
            )
        if epi["estoque"] < item["qtd"]:
            rotulo = f"{epi['nome']} (Tam {epi['tamanho']})" if epi["tamanho"] else epi["nome"]
            return None, (
                f"Saldo insuficiente de {rotulo}: a retirada pede {item['qtd']} e há "
                f"{epi['estoque']} em estoque. Nada foi lançado — ajuste esse item e "
                "confirme de novo."
            )
        # CA VENCIDO BARRA A ENTREGA. Ver epi/ca.py: EPI com CA vencido não é
        # EPI válido na NR-06, e a ficha assinada viraria prova de que a
        # empresa entregou assim. Sem data NÃO barra — é desconhecido, não
        # vencido.
        vencido, motivo = ca_epi.impede_entrega(epi["vencimento_ca"])
        if vencido:
            rotulo = f"{epi['nome']} (Tam {epi['tamanho']})" if epi["tamanho"] else epi["nome"]
            return None, (
                f"{rotulo} está com o {motivo} (CA {epi['ca'] or '-'}, venceu em "
                f"{epi['vencimento_ca']}). Não é permitido entregar EPI com CA vencido. "
                "Nada foi lançado — atualize o CA em Estoque ou tire esse item da lista."
            )

        situacao_ca, dias_ca = ca_epi.situacao(epi["vencimento_ca"])
        resolvidos.append({
            "barcode": item["barcode"], "qtd": item["qtd"], "nome": epi["nome"],
            "ca": epi["ca"], "tamanho": epi["tamanho"],
            "situacao_ca": situacao_ca, "dias_ca": dias_ca,
        })
    return resolvidos, None


@bp.route("/desafio-digital")
@requer_permissao("LANÇAMENTO", "editar")
def desafio_digital():
    """Emite o desafio que a ponte vai responder assinado.

    Entrega o template cadastrado da pessoa junto, assinado: a ponte precisa
    dele pra comparar, e a assinatura impede que o navegador mande comparar
    contra um template escolhido por ele.
    """
    db = get_db()
    nome = (request.args.get("funcionario") or "").strip()
    funcionario = db.execute(
        "SELECT id, ativo FROM funcionarios WHERE nome = ?", (nome,)
    ).fetchone()
    if funcionario is None or not funcionario["ativo"]:
        return jsonify({"ok": False, "erro": "Pessoa não encontrada ou desligada."})

    template = idbio.template_do_funcionario(db, funcionario["id"])
    if not template:
        return jsonify({"ok": False, "erro": "Essa pessoa não tem digital cadastrada."})

    assinatura_ponte.limpar_antigos(db)
    desafio = assinatura_ponte.criar_desafio(db, funcionario["id"], template)
    if desafio is None:
        return jsonify({
            "ok": False,
            "erro": "A conferência por digital não está configurada neste servidor.",
        })
    return jsonify({"ok": True, "desafio": desafio})


@bp.route("/", methods=["POST"])
@requer_permissao("LANÇAMENTO", "editar")
def lancar():
    plantas_permitidas = current_user.plantas_atribuidas("LANÇAMENTO", "editar")
    planta = request.form.get("planta") or (plantas_permitidas[0] if plantas_permitidas else None)
    checar_permissao_planta(planta, "LANÇAMENTO", "editar")

    def voltar():
        return redirect(url_for("lancamento.index", planta=planta))

    func = (request.form.get("funcionario") or "").strip()
    setor = (request.form.get("setor") or "").strip()

    itens, erro = _ler_itens_do_form()
    if erro:
        flash(erro, "erro")
        return voltar()
    if not func:
        flash("Selecione a pessoa antes de lançar.", "erro")
        return voltar()

    db = get_db()

    # Garante que o funcionário está cadastrado e ativo (evita nome digitado
    # errado, o que quebraria a Ficha de EPI e o relatório de Trocas mais
    # tarde, e evita lançar EPI pra quem já foi desligado).
    funcionario = db.execute("SELECT id, ativo FROM funcionarios WHERE nome = ?", (func,)).fetchone()
    if funcionario is None:
        flash(f"'{func}' não está cadastrado. Cadastre-o na aba FUNCIONÁRIOS antes de lançar.", "erro")
        return voltar()
    if not funcionario["ativo"]:
        flash(f"'{func}' está desligado — não é possível lançar EPI para ele.", "erro")
        return voltar()

    resolvidos, erro = _conferir_itens(db, _juntar_por_codigo(itens), planta)
    if erro:
        flash(erro, "erro")
        return voltar()

    # Como a pessoa foi identificada (rosto, digital ou escolhida à mão).
    # É rastro de auditoria, não autorização: quem decide se a entrega vale é
    # o PIN, logo abaixo. Por isso um valor adulterado aqui só vira "manual",
    # nunca deixa de pedir PIN.
    identificado_por = (request.form.get("identificado_por") or "").strip()
    if identificado_por not in ("rosto", "digital"):
        identificado_por = "manual"
    identificacao_distancia = None
    if identificado_por == "rosto":
        try:
            identificacao_distancia = float(request.form.get("identificacao_distancia"))
        except (TypeError, ValueError):
            identificacao_distancia = None

    # --- CONFIRMAÇÃO PELO PIN DO COLABORADOR ---
    # Por último de propósito: errar o PIN gasta uma das tentativas até o
    # bloqueio, e seria injusto gastar uma delas num lançamento que ia falhar
    # de qualquer jeito por falta de saldo ou código errado.
    #
    # Sem PIN correto não lança — decisão do usuário, ao contrário da
    # confirmação por rosto antiga, que deixava passar. Em troca, a ficha de
    # EPI passa a valer como prova de que a pessoa confirmou o recebimento.
    modo_confirmacao, template_cadastrado = _modo_confirmacao(db, funcionario["id"])
    confirmacao_score = None

    if modo_confirmacao == "digital":
        # DOIS CAMINHOS, os dois seguros, nenhum deles acreditando no
        # navegador:
        #
        #  (a) VEREDITO ASSINADO pela ponte da estação. É o caminho da web:
        #      o servidor roda numa VM sem leitor, e o SDK recusa comparar
        #      sem o aparelho. Ver epi/assinatura_ponte.py.
        #  (b) CONFERÊNCIA NO PRÓPRIO SERVIDOR, quando ele tem o leitor por
        #      perto (o caso de uma instalação numa máquina só).
        nonce = (request.form.get("desafio_nonce") or "").strip()
        if nonce:
            try:
                confirmacao_score = int(request.form.get("desafio_score"))
            except (TypeError, ValueError):
                confirmacao_score = 0
            bateu_informado = request.form.get("desafio_bateu") == "1"
            ok, erro = assinatura_ponte.conferir_veredito(
                db, funcionario["id"], nonce, bateu_informado, confirmacao_score,
                request.form.get("desafio_assinatura"),
            )
            if erro:
                flash(erro, "erro")
                return voltar()
            if not ok:
                flash(
                    f"A digital não confere com a cadastrada para '{func}' "
                    f"(score {confirmacao_score}). Nada foi lançado.",
                    "erro",
                )
                return voltar()
        else:
            template_lido = (request.form.get("template_lido") or "").strip()
            if not template_lido:
                flash("Leitura da digital não recebida. Nada foi lançado.", "erro")
                return voltar()
            try:
                bateu, confirmacao_score = verificacao_digital.confere(
                    template_lido, template_cadastrado
                )
            except verificacao_digital.VerificacaoIndisponivel as erro:
                # Falha de ambiente não pode virar "a digital não confere":
                # seria acusar a pessoa de um problema que é da estação.
                flash(f"Não foi possível conferir a digital. Nada foi lançado. {erro}", "erro")
                return voltar()
            if not bateu:
                flash(
                    f"A digital não confere com a cadastrada para '{func}' "
                    f"(score {confirmacao_score}). Nada foi lançado.",
                    "erro",
                )
                return voltar()
        confirmado_por = "digital"
    else:
        confirmado_por = "senha"

    pin = (request.form.get("pin") or "").strip()
    situacao = pins.situacao(db, funcionario["id"]) if modo_confirmacao == "pin" else pins.OK

    if modo_confirmacao == "pin" and situacao == pins.BLOQUEADO:
        flash(
            f"O PIN de '{func}' está bloqueado por excesso de tentativas. "
            "Peça a quem cuida do cadastro de funcionários para redefinir.",
            "erro",
        )
        return voltar()

    if modo_confirmacao == "pin" and situacao == pins.SEM_PIN:
        # Primeira entrega da pessoa: ela cria o PIN aqui mesmo, digitando
        # duas vezes. Nada é gravado se as duas não baterem.
        pin_repetido = (request.form.get("pin_repetido") or "").strip()
        erro_formato = pins.validar_formato(pin)
        if erro_formato:
            flash(f"{func} ainda não tem PIN. {erro_formato}", "erro")
            return voltar()
        if pin != pin_repetido:
            flash("Os dois PINs digitados não são iguais. Nada foi lançado.", "erro")
            return voltar()
        pins.definir(db, funcionario["id"], pin)
        auditoria.registrar(
            "pin_criado", detalhe=func, usuario_id=current_user.id, login=current_user.login,
        )
    elif modo_confirmacao == "pin":
        resultado, restantes = pins.verificar(db, funcionario["id"], pin)
        db.commit()  # grava o contador de tentativas mesmo quando não lança
        if resultado == pins.BLOQUEADO:
            auditoria.registrar(
                "pin_bloqueado", detalhe=func, usuario_id=current_user.id, login=current_user.login,
            )
            flash(
                f"PIN incorreto. O PIN de '{func}' foi bloqueado por excesso de tentativas — "
                "peça a quem cuida do cadastro de funcionários para redefinir.",
                "erro",
            )
            return voltar()
        if resultado != pins.OK:
            flash(
                f"PIN incorreto. Nada foi lançado. "
                f"{restantes} tentativa{'s' if restantes != 1 else ''} antes do bloqueio.",
                "erro",
            )
            return voltar()

    data_entrega = data_iso_para_br(request.form.get("data")) or data_hoje_br()
    # Carimbo de quando o registro foi criado, pelo relógio do servidor —
    # separado de "data_entrega", que quem lança escolhe e pode retroagir.
    lancado_em = datetime.now().strftime("%d/%m/%Y %H:%M")

    # Identificador da retirada: um PIN digitado confirma a lista INTEIRA, e
    # essas linhas precisam dizer isso. Sem ele, cinco entregas gravadas lado
    # a lado dariam a entender cinco confirmações separadas — mais do que de
    # fato aconteceu, e numa ficha que serve de prova isso não pode acontecer.
    retirada_id = uuid.uuid4().hex[:12]

    for item in resolvidos:
        db.execute(
            "UPDATE epis SET estoque = estoque - ? WHERE codigo_barras = ? AND planta = ?",
            (item["qtd"], item["barcode"], planta),
        )
        db.execute(
            "INSERT INTO entregas (funcionario, setor, epi_nome, ca, data, qtd_entregue, tamanho, planta, "
            "confirmado_por, confirmacao_distancia, identificado_por, identificacao_distancia, "
            "lancado_por_id, lancado_por, lancado_em, retirada_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (func, setor, item["nome"], item["ca"], data_entrega, item["qtd"], item["tamanho"], planta,
             confirmado_por, confirmacao_score, identificado_por, identificacao_distancia,
             current_user.id, current_user.login, lancado_em, retirada_id),
        )
    # Um commit só: ou a retirada inteira entra, ou nada entra. Sem isso, uma
    # falha no meio deixaria metade dos itens baixados do estoque e a outra
    # metade não, com o PIN já gasto.
    db.commit()

    # Aviso, não bloqueio: o EPI ainda é válido hoje, mas quem entrega é
    # quem tem como pedir a reposição a tempo.
    proximos = [
        i for i in resolvidos if i.get("situacao_ca") == ca_epi.VENCE_EM_BREVE
    ]
    for item in proximos:
        flash(
            f"Atenção: o CA de {item['nome']} {ca_epi.rotulo(item['situacao_ca'], item['dias_ca'])}. "
            "Providencie a troca antes do vencimento.",
            "erro",
        )

    pecas = sum(item["qtd"] for item in resolvidos)
    if len(resolvidos) == 1:
        item = resolvidos[0]
        rotulo = f"{item['nome']} (Tam {item['tamanho']})" if item["tamanho"] else item["nome"]
        como = "pela digital" if confirmado_por == "digital" else "pelo PIN"
        flash(f"{item['qtd']}x {rotulo} -> {func} registrado, confirmado {como}.", "sucesso")
    else:
        flash(
            f"Retirada de {len(resolvidos)} itens ({pecas} peças) para {func} "
            + ("registrada, confirmada por uma leitura de digital."
               if confirmado_por == "digital" else
               "registrada, confirmada por um PIN."),
            "sucesso",
        )

    return voltar()
