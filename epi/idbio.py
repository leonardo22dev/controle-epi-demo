"""Leitura do cadastro de digitais do IdBioTeste — o sistema de biometria
desenvolvido à parte (app .NET, `IdBioTeste.exe`).

POR QUE É ASSIM: o IdBioTeste é um aplicativo de janela compilado, sem
código-fonte disponível e sem nenhuma interface de rede ou de linha de
comando — verificado nos símbolos do assembly: ele chama o SDK da Control iD
direto (CIDBIO_Init, CIDBIO_CaptureImageAndTemplate, CIDBIO_MatchTemplates) e
não abre porta nenhuma. Logo não há como "chamar" aquele sistema; a única
superfície de contato é o arquivo que ele grava, `cadastros.json`.

Por decisão do usuário (26/11/2026), o IdBioTeste é o DONO da biometria:
quem cadastra digital é ele. Este módulo apenas LÊ o arquivo — nunca escreve,
nunca move, nunca reformata. O sistema de EPI é consumidor.

Formato de cada item do arquivo (confirmado no cadastro real):
    {"Id": 1, "Nome": "leo", "Email": "...", "Template": "<base64>",
     "Qualidade": 76, "CriadoEm": "2026-11-25 16:11:04"}

O template é do mesmo formato que o resto do sistema já usa (cabeçalho
`ICRS21`), gerado pela MESMA libcidbio.dll — as cópias do SDK no IdBioTeste,
no app_biometria e na ponte do epi_web são bit a bit idênticas (mesmo md5).
Não há conversão a fazer.

O vínculo entre uma pessoa do IdBioTeste e um funcionário do EPI NÃO mora
aqui nem lá: mora na tabela `biometria_vinculos` do gestao_epi.db. Os nomes
não casam sozinhos ("leo" não é "LEONARDO DE OLIVEIRA BRITO"), e inventar
uma correspondência por semelhança de nome, numa coisa que decide quem
recebeu EPI, seria pior do que pedir o vínculo uma vez.
"""
import base64
import binascii
import json
import os
from datetime import datetime

from flask import current_app


class CadastroIndisponivel(Exception):
    """Não deu pra ler o arquivo de cadastros (sumiu, sem permissão, JSON
    quebrado). A mensagem é escrita pra aparecer na tela pro usuário."""


def caminho_cadastros():
    """Onde está o cadastros.json do IdBioTeste. Configurável porque hoje o
    app mora em Downloads, que é pasta volátil — mover o app não deve exigir
    mexer em código."""
    return current_app.config.get("IDBIO_CADASTROS_JSON")


def _normalizar(item, indice):
    """Converte um item cru do JSON no formato que o resto do sistema usa.
    Devolve None para item inaproveitável (sem template, por exemplo), em vez
    de deixar passar um cadastro que nunca vai identificar ninguém."""
    if not isinstance(item, dict):
        return None
    template = (item.get("Template") or "").strip()
    if not template:
        return None
    try:
        cadastro_id = int(item.get("Id"))
    except (TypeError, ValueError):
        # Sem Id não há como manter o vínculo estável entre uma leitura do
        # arquivo e a seguinte; a posição na lista não serve, porque muda.
        return None
    qualidade = item.get("Qualidade")
    try:
        qualidade = int(qualidade)
    except (TypeError, ValueError):
        qualidade = None
    return {
        "cadastro_id": cadastro_id,
        "nome": (item.get("Nome") or "").strip() or f"(sem nome #{indice + 1})",
        "email": (item.get("Email") or "").strip(),
        "template": template,
        "qualidade": qualidade,
        "criado_em": (item.get("CriadoEm") or "").strip(),
    }


def ler_cadastros():
    """Lista de cadastros do IdBioTeste, já normalizada.

    Levanta CadastroIndisponivel com mensagem pronta pra tela. Não guarda
    cache: o arquivo é pequeno e é gravado por OUTRO programa enquanto este
    roda — cache aqui significaria o EPI não enxergar uma digital que acabou
    de ser cadastrada ao lado.
    """
    caminho = caminho_cadastros()
    if not caminho:
        raise CadastroIndisponivel(
            "O caminho do cadastro de digitais do IdBioTeste não está configurado "
            "(IDBIO_CADASTROS_JSON)."
        )
    if not os.path.exists(caminho):
        raise CadastroIndisponivel(
            f"Não encontrei o arquivo de digitais do IdBioTeste em '{caminho}'. "
            "Se o app foi movido de pasta, atualize o caminho na configuração."
        )
    try:
        with open(caminho, encoding="utf-8-sig") as arquivo:
            crus = json.load(arquivo)
    except (OSError, ValueError) as erro:
        raise CadastroIndisponivel(
            f"Não consegui ler '{caminho}': {erro}. O arquivo pode estar sendo "
            "gravado pelo IdBioTeste neste momento — tente de novo em instantes."
        )
    if not isinstance(crus, list):
        raise CadastroIndisponivel(
            f"'{caminho}' não tem o formato esperado (era pra ser uma lista de cadastros)."
        )

    cadastros = []
    for indice, item in enumerate(crus):
        normalizado = _normalizar(item, indice)
        if normalizado is not None:
            cadastros.append(normalizado)
    return cadastros


def info_arquivo():
    """Dados do arquivo pra mostrar na tela: existe, quando mudou, quantos
    cadastros. Nunca levanta — é informação de diagnóstico."""
    caminho = caminho_cadastros()
    dados = {"caminho": caminho, "existe": False, "modificado_em": None, "total": 0, "erro": None}
    if not caminho or not os.path.exists(caminho):
        dados["erro"] = "arquivo não encontrado"
        return dados
    dados["existe"] = True
    try:
        dados["modificado_em"] = datetime.fromtimestamp(
            os.path.getmtime(caminho)
        ).strftime("%d/%m/%Y %H:%M")
    except OSError:
        pass
    try:
        dados["total"] = len(ler_cadastros())
    except CadastroIndisponivel as erro:
        dados["erro"] = str(erro)
    return dados


# --- vínculo pessoa do IdBioTeste <-> funcionário do EPI --------------------

PREFIXO_TEMPLATE = b"ICRS21"
TAMANHO_MAX_TEMPLATE = 64 * 1024
LIMITE_CADASTROS_RECEBIDOS = 2000


def validar_template(template):
    """None se o template serve; senão a mensagem de erro.

    Necessário porque, em produção, o template chega do NAVEGADOR (a estação
    é quem lê o arquivo do IdBioTeste — o servidor não o enxerga). Isso é uma
    ação de quem administra o cadastro, e fica na auditoria, mas aceitar
    qualquer coisa sem olhar gravaria lixo que só ia falhar silenciosamente
    na hora de identificar alguém.
    """
    template = (template or "").strip()
    if not template:
        return "A digital veio vazia."
    if len(template) > TAMANHO_MAX_TEMPLATE:
        return "A digital recebida é grande demais."
    try:
        cru = base64.b64decode(template, validate=True)
    except (ValueError, binascii.Error):
        return "A digital recebida não está num formato reconhecido."
    if not cru.startswith(PREFIXO_TEMPLATE):
        return "A digital recebida não é do formato que o leitor gera."
    return None


def cadastros_recebidos(bruto):
    """Valida a lista de digitais que a ESTAÇÃO mandou. Devolve (lista, erro).

    Vem do navegador, então nada aqui é tomado como verdade: cada template
    passa por validar_template() antes de aparecer na tela, e o que não
    passa é descartado em vez de virar um vínculo que nunca identificaria
    ninguém.
    """
    try:
        crus = json.loads(bruto)
    except ValueError:
        return None, "A lista de digitais enviada pela estação não pôde ser lida."
    if not isinstance(crus, list):
        return None, "A lista de digitais enviada pela estação está em formato inesperado."
    if len(crus) > LIMITE_CADASTROS_RECEBIDOS:
        return None, f"A estação enviou mais de {LIMITE_CADASTROS_RECEBIDOS} digitais."

    cadastros, descartados = [], 0
    for item in crus:
        if not isinstance(item, dict):
            descartados += 1
            continue
        try:
            cadastro_id = int(item.get("cadastro_id"))
        except (TypeError, ValueError):
            descartados += 1
            continue
        template = (item.get("template") or "").strip()
        if validar_template(template) is not None:
            descartados += 1
            continue
        qualidade = item.get("qualidade")
        try:
            qualidade = int(qualidade)
        except (TypeError, ValueError):
            qualidade = None
        cadastros.append({
            "cadastro_id": cadastro_id,
            "nome": str(item.get("nome") or "").strip() or f"(sem nome #{cadastro_id})",
            "email": str(item.get("email") or "").strip(),
            "template": template,
            "qualidade": qualidade,
            "criado_em": str(item.get("criado_em") or "").strip(),
        })
    erro = None
    if descartados:
        erro = f"{descartados} digital(is) enviada(s) pela estação foram ignoradas por estarem inválidas."
    return cadastros, erro


def vinculos_por_cadastro(db):
    """{cadastro_id: {funcionario_id, nome, setor, ativo, template, ...}}."""
    linhas = db.execute(
        "SELECT v.cadastro_id, v.funcionario_id, v.template, v.qualidade, "
        "v.sincronizado_em, f.nome, f.setor, f.ativo "
        "FROM biometria_vinculos v JOIN funcionarios f ON f.id = v.funcionario_id"
    ).fetchall()
    return {
        linha["cadastro_id"]: {
            "funcionario_id": linha["funcionario_id"],
            "nome": linha["nome"],
            "setor": linha["setor"],
            "ativo": linha["ativo"],
            "template": linha["template"],
            "qualidade": linha["qualidade"],
            "sincronizado_em": linha["sincronizado_em"],
        }
        for linha in linhas
    }


def guardar_template(db, cadastro_id, cadastro):
    """Copia o template do IdBioTeste pro banco do epi_web. Quem chama faz o
    commit."""
    db.execute(
        "UPDATE biometria_vinculos SET template=?, qualidade=?, nome_no_idbio=?, "
        "sincronizado_em=? WHERE cadastro_id=?",
        (cadastro["template"], cadastro["qualidade"], cadastro["nome"],
         datetime.now().strftime("%d/%m/%Y %H:%M"), cadastro_id),
    )


def template_do_funcionario(db, funcionario_id):
    """Template vinculado a esta pessoa, lido do BANCO — nunca do arquivo.

    Ler do banco e o que faz a identificacao funcionar na web: o servidor em
    producao nao tem acesso ao cadastros.json, que mora na estacao."""
    linha = db.execute(
        "SELECT template FROM biometria_vinculos WHERE funcionario_id=?",
        (funcionario_id,),
    ).fetchone()
    return linha["template"] if linha else None


def candidatos_para_identificacao(db):
    """Templates que valem pra identificar, já com o funcionário do EPI junto.

    Só entram cadastros VINCULADOS a funcionário ATIVO: identificar alguém
    que não está ligado a ninguém, ou que foi desligado, não serviria pra
    lançar EPI e só daria a impressão de que o sistema reconheceu a pessoa.
    """
    candidatos = []
    for cadastro_id, vinculo in vinculos_por_cadastro(db).items():
        # Template do BANCO, nao do arquivo: e o unico que existe em
        # producao, onde o servidor nao enxerga a pasta do IdBioTeste.
        if not vinculo["ativo"] or not vinculo["template"]:
            continue
        candidatos.append({
            "cadastro_id": cadastro_id,
            "funcionario_id": vinculo["funcionario_id"],
            "nome": vinculo["nome"],
            "setor": vinculo["setor"] or "",
            "template": vinculo["template"],
        })
    return candidatos
