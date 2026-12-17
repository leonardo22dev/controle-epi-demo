# -*- coding: utf-8 -*-
"""Popula o banco da DEMO com dados inventados.

Nada aqui é dado real: nomes, CAs, notas fiscais e logins são fictícios,
gerados só pra tela ter o que mostrar num print. Nenhum dado de pessoa real
entra neste banco — é justamente o ponto deste arquivo existir.
"""
import json
import os
import random
import sqlite3
import sys
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("DATABASE_PATH", "demo.db")

from epi.constants import ACOES, MODULOS_GLOBAIS, MODULOS_PLANTA, PLANTAS, permissoes_vazias
from epi.db import init_db
from epi.security import gerar_hash

BANCO = os.path.join(os.path.dirname(os.path.abspath(__file__)), "demo.db")
HOJE = datetime(2026, 12, 16)
PIN_DEMO = "2468"   # publicado no README — é demonstração, nada aqui é real
random.seed(42)  # demo reproduzível: mesmo print se precisar refazer

MATRIZ, FILIAL02, FILIAL03 = PLANTAS


def br(data):
    return data.strftime("%d/%m/%Y")


def carimbo(data, hora=None, minuto=None):
    hora = random.randint(7, 16) if hora is None else hora
    minuto = random.randint(0, 59) if minuto is None else minuto
    return data.strftime("%d/%m/%Y") + " %02d:%02d" % (hora, minuto)


# --- PESSOAS (inventadas) ---------------------------------------------------
PESSOAS = [
    ("ALEXANDRE MOREIRA PINTO", "Montador", "PRODUÇÃO", MATRIZ, 2022, True),
    ("BEATRIZ CARDOSO RAMOS", "Analista de Qualidade", "QUALIDADE", MATRIZ, 2023, True),
    ("CAIO FERNANDES LOPES", "Soldador", "PRODUÇÃO", MATRIZ, 2021, True),
    ("DANIELA ALVES PEREIRA", "Almoxarife", "ALMOXARIFADO", MATRIZ, 2020, True),
    ("EDUARDO MARTINS SOUZA", "Eletricista de Manutenção", "MANUTENÇÃO", MATRIZ, 2019, True),
    ("FERNANDA RIBEIRO COSTA", "Técnica de Segurança", "SESMT", MATRIZ, 2023, True),
    ("GUSTAVO ARAÚJO NEVES", "Operador de Empilhadeira", "LOGÍSTICA", MATRIZ, 2022, True),
    ("HELENA BARROS SIQUEIRA", "Auxiliar de Produção", "PRODUÇÃO", MATRIZ, 2024, True),
    ("IGOR TEIXEIRA MENDONÇA", "Mecânico", "MANUTENÇÃO", MATRIZ, 2021, True),
    ("JULIANA PRADO MACHADO", "Inspetora de Qualidade", "QUALIDADE", MATRIZ, 2023, True),
    ("KLEBER DOS SANTOS ROCHA", "Pintor Industrial", "PINTURA", MATRIZ, 2020, True),
    ("LARISSA GOMES FONSECA", "Assistente Administrativo", "ADMINISTRATIVO", MATRIZ, 2024, True),
    ("MARCELO VIEIRA DUARTE", "Montador", "PRODUÇÃO", MATRIZ, 2018, False),
    ("NATÁLIA CAMPOS BRAGA", "Auxiliar de Logística", "LOGÍSTICA", FILIAL02, 2023, True),
    ("OTÁVIO LIMA FARIAS", "Montador", "PRODUÇÃO", FILIAL02, 2022, True),
    ("PRISCILA NUNES ANDRADE", "Operadora de Máquina", "PRODUÇÃO", FILIAL02, 2024, True),
    ("RAFAEL CORREIA BATISTA", "Eletricista", "ELÉTRICA", FILIAL02, 2021, True),
    ("SIMONE AZEVEDO CUNHA", "Almoxarife", "ALMOXARIFADO", FILIAL02, 2022, True),
    ("THIAGO MONTEIRO SALES", "Soldador", "PRODUÇÃO", FILIAL02, 2023, True),
    ("VANESSA DUTRA MELO", "Auxiliar de Produção", "PRODUÇÃO", FILIAL03, 2024, True),
    ("WAGNER PACHECO ROSA", "Mecânico", "MANUTENÇÃO", FILIAL03, 2020, True),
    ("YASMIN TAVARES PINHEIRO", "Técnica de Segurança", "SESMT", FILIAL03, 2023, True),
    ("ANDRÉ LUIZ CAVALCANTE", "Pintor Industrial", "PINTURA", FILIAL03, 2021, True),
    ("BRUNO ESTEVES GALVÃO", "Montador", "PRODUÇÃO", FILIAL03, 2022, True),
    ("CAROLINA XAVIER MOTA", "Analista de Processos", "QUALIDADE", FILIAL03, 2024, True),
    ("DIEGO SAMPAIO FREITAS", "Operador de Empilhadeira", "LOGÍSTICA", FILIAL03, 2019, False),
]

# --- EPIs (nome, CA, saldo, dias de troca, tamanho, vencimento do CA) -------
EPIS = {
    MATRIZ: [
        ("CAPACETE DE SEGURANÇA COM ABA FRONTAL", "31469", 46, 900, None, HOJE + timedelta(days=620)),
        ("PROTETOR AURICULAR TIPO PLUG", "38245", 310, 90, None, HOJE + timedelta(days=410)),
        ("ÓCULOS DE PROTEÇÃO INCOLOR", "40887", 128, 150, None, HOJE + timedelta(days=260)),
        ("LUVA DE VAQUETA CANO CURTO", "27512", 74, 120, "G", HOJE + timedelta(days=95)),
        ("BOTINA DE SEGURANÇA BICO COMPOSITE", "42115", 22, 300, "41", HOJE + timedelta(days=540)),
        ("CREME PROTETOR PARA AS MÃOS", "11093", 58, 90, None, HOJE + timedelta(days=22)),
        ("CAMISETA DE UNIFORME M", "—", 40, 180, "M", None),
        ("CAMISETA DE UNIFORME G", "—", 36, 180, "G", None),
        ("PROTETOR SOLAR FPS 60", "19835", 9, 90, None, HOJE - timedelta(days=37)),
        ("MÁSCARA PFF2 SEM VÁLVULA", "38503", 4, 30, None, HOJE + timedelta(days=180)),
    ],
    FILIAL02: [
        ("CAPACETE DE SEGURANÇA COM ABA FRONTAL", "31469", 28, 900, None, HOJE + timedelta(days=620)),
        ("PROTETOR AURICULAR TIPO PLUG", "38245", 160, 90, None, HOJE + timedelta(days=410)),
        ("ÓCULOS DE PROTEÇÃO INCOLOR", "40887", 65, 150, None, HOJE + timedelta(days=260)),
        ("LUVA DE MALHA PIGMENTADA", "30215", 3, 60, "M", HOJE + timedelta(days=11)),
        ("BOTINA DE SEGURANÇA BICO COMPOSITE", "42115", 17, 300, "40", HOJE + timedelta(days=540)),
        ("CAMISETA DE UNIFORME G", "—", 24, 180, "G", None),
    ],
    FILIAL03: [
        ("PROTETOR AURICULAR TIPO PLUG", "38245", 142, 90, None, HOJE + timedelta(days=410)),
        ("ÓCULOS DE PROTEÇÃO INCOLOR", "40887", 51, 150, None, HOJE + timedelta(days=260)),
        ("LUVA DE VAQUETA CANO CURTO", "27512", 33, 120, "G", HOJE + timedelta(days=95)),
        ("BOTINA DE SEGURANÇA BICO COMPOSITE", "42115", 19, 300, "42", HOJE + timedelta(days=540)),
        ("CREME PROTETOR PARA AS MÃOS", "11093", 27, 90, None, HOJE + timedelta(days=22)),
        ("CAMISETA DE UNIFORME M", "—", 21, 180, "M", None),
        ("AVENTAL DE RASPA", "29640", 8, 240, None, HOJE + timedelta(days=330)),
    ],
}

OPERADORES = {MATRIZ: ("ALMOX.MATRIZ", 2), FILIAL02: ("ALMOX.FILIAL02", 3),
              FILIAL03: ("ALMOX.FILIAL03", 4)}


def grade(ver=False, editar=False, excluir=False, modulos=None):
    return {m: {"ver": ver, "editar": editar, "excluir": excluir}
            for m in (modulos or MODULOS_PLANTA)}


def montar_usuarios():
    """Quatro perfis diferentes — a tela de Usuários fica sem graça se todo
    mundo for administrador."""
    almox_matriz = permissoes_vazias()
    almox_matriz["global"]["FUNCIONÁRIOS"] = {"ver": True, "editar": True, "excluir": False}
    almox_matriz["plantas"][MATRIZ] = grade(ver=True, editar=True)
    almox_matriz["plantas"][FILIAL02] = grade(ver=True)

    almox_f02 = permissoes_vazias()
    almox_f02["global"]["FUNCIONÁRIOS"] = {"ver": True, "editar": False, "excluir": False}
    almox_f02["plantas"][FILIAL02] = grade(ver=True, editar=True)

    almox_f03 = permissoes_vazias()
    almox_f03["global"]["FUNCIONÁRIOS"] = {"ver": True, "editar": False, "excluir": False}
    almox_f03["plantas"][FILIAL03] = grade(ver=True, editar=True)

    seguranca = permissoes_vazias()
    seguranca["global"]["FUNCIONÁRIOS"] = {"ver": True, "editar": False, "excluir": False}
    for planta in PLANTAS:
        seguranca["plantas"][planta] = grade(ver=True, modulos=["HISTÓRICO", "FICHAS EPI", "TROCAS"])

    return [
        ("ADMIN", gerar_hash("demo1234"), 1, json.dumps(permissoes_vazias())),
        ("ALMOX.MATRIZ", gerar_hash("demo1234"), 0, json.dumps(almox_matriz)),
        ("ALMOX.FILIAL02", gerar_hash("demo1234"), 0, json.dumps(almox_f02)),
        ("ALMOX.FILIAL03", gerar_hash("demo1234"), 0, json.dumps(almox_f03)),
        ("SEGURANCA.TRABALHO", gerar_hash("demo1234"), 0, json.dumps(seguranca)),
    ]


def main():
    for sufixo in ("", "-wal", "-shm"):
        if os.path.exists(BANCO + sufixo):
            os.remove(BANCO + sufixo)
    init_db(BANCO)
    conexao = sqlite3.connect(BANCO)
    conexao.row_factory = sqlite3.Row
    cur = conexao.cursor()

    cur.execute("DELETE FROM usuarios")
    # zera a sequencia pra o admin ficar com id 1 (o login automatico da
    # demo entra por id, e e mais simples assim)
    cur.execute("DELETE FROM sqlite_sequence WHERE name = 'usuarios'")
    cur.executemany(
        "INSERT INTO usuarios (login, senha_hash, is_admin, permissoes) VALUES (?,?,?,?)",
        montar_usuarios())

    # --- pessoas
    por_planta = {p: [] for p in PLANTAS}
    for nome, funcao, setor, planta, ano, ativo in PESSOAS:
        admissao = datetime(ano, random.randint(1, 12), random.randint(1, 28))
        desligamento = None if ativo else br(HOJE - timedelta(days=random.randint(40, 200)))
        cur.execute(
            "INSERT INTO funcionarios (nome, funcao, setor, data_admissao, ativo, data_desligamento) "
            "VALUES (?,?,?,?,?,?)",
            (nome, funcao, setor, br(admissao), 1 if ativo else 0, desligamento))
        if ativo:
            por_planta[planta].append((cur.lastrowid, nome, setor))

    # --- estoque
    catalogo = {}
    for planta, itens in EPIS.items():
        for nome, ca, saldo, dias, tamanho, venc in itens:
            codigo = "".join(random.choices("0123456789", k=13))
            cur.execute(
                "INSERT INTO epis (codigo_barras, nome, ca, estoque, validade_meses, tamanho, "
                "planta, vencimento_ca) VALUES (?,?,?,?,?,?,?,?)",
                (codigo, nome, ca, saldo, dias, tamanho, planta, br(venc) if venc else None))
            catalogo.setdefault(planta, []).append(
                {"id": cur.lastrowid, "nome": nome, "ca": ca, "tamanho": tamanho, "dias": dias})

    # --- entregas: o miolo da demo. Cada pessoa retira 3 a 7 itens ao longo
    # do ano, às vezes vários no mesmo dia (mesma retirada, um PIN só).
    confirmacoes = ["digital"] * 5 + ["senha"] * 3 + ["rosto"] * 2 + [None]
    total_entregas = 0
    for planta, pessoas in por_planta.items():
        login_op, id_op = OPERADORES[planta]
        for func_id, nome, setor in pessoas:
            for _ in range(random.randint(3, 7)):
                dia = HOJE - timedelta(days=random.randint(5, 330))
                retirada = "%s-%s" % (func_id, dia.strftime("%Y%m%d"))
                confirmado = random.choice(confirmacoes)
                for epi in random.sample(catalogo[planta], random.randint(1, 2)):
                    cur.execute(
                        "INSERT INTO entregas (funcionario, setor, epi_nome, ca, data, qtd_entregue, "
                        "tamanho, planta, confirmado_por, lancado_por_id, lancado_por, lancado_em, "
                        "identificado_por, retirada_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (nome, setor, epi["nome"], epi["ca"], br(dia), random.choice([1, 1, 1, 2]),
                         epi["tamanho"], planta, confirmado, id_op, login_op,
                         carimbo(dia), "rosto" if confirmado else None, retirada))
                    total_entregas += 1

    # --- base de trocas vinda de planilha (o recurso novo): só na Filial 03,
    # pra tela mostrar as duas origens lado a lado.
    importadas = 0
    for func_id, nome, setor in por_planta[FILIAL03][:5]:
        for epi in catalogo[FILIAL03][:3]:
            dia = HOJE - timedelta(days=random.randint(60, 400))
            cur.execute(
                "INSERT OR IGNORE INTO trocas_importadas (funcionario, epi_nome, planta, data, "
                "origem, importado_em, login) VALUES (?,?,?,?,?,?,?)",
                (nome, epi["nome"], FILIAL03, br(dia), "controle_epi_2026.xlsx",
                 carimbo(HOJE - timedelta(days=2), 9, 14), "ADMIN"))
            importadas += cur.rowcount

    # --- entradas de estoque e transferências entre plantas
    for planta, itens in catalogo.items():
        for epi in random.sample(itens, min(4, len(itens))):
            dia = HOJE - timedelta(days=random.randint(10, 160))
            cur.execute(
                "INSERT INTO historico_estoque (epi_id, qtd_entrada, data_entrada, nf) VALUES (?,?,?,?)",
                (epi["id"], random.choice([20, 24, 50, 100]), br(dia),
                 "NF %d" % random.randint(10000, 99999)))
    for _ in range(6):
        origem, destino = random.sample(PLANTAS, 2)
        epi = random.choice(catalogo[origem])
        dia = HOJE - timedelta(days=random.randint(3, 120))
        login_op, id_op = OPERADORES[origem]
        cur.execute(
            "INSERT INTO transferencias_estoque (epi_nome, codigo_barras, tamanho, planta_origem, "
            "planta_destino, quantidade, data, usuario_id, login) VALUES (?,?,?,?,?,?,?,?,?)",
            (epi["nome"], "".join(random.choices("0123456789", k=13)), epi["tamanho"],
             origem, destino, random.choice([5, 10, 12, 20]), carimbo(dia), id_op, login_op))

    # --- log de auditoria
    acoes = [
        ("LOGIN", "sessão iniciada"),
        ("ENTREGA", "2 itens entregues, recebimento confirmado por digital"),
        ("ESTOQUE", "entrada de 50 un. em PROTETOR AURICULAR TIPO PLUG"),
        ("PERMISSAO", "permissões de ALMOX.FILIAL02 alteradas"),
        ("TRANSFERENCIA", "10 un. transferidas entre plantas"),
        ("FICHA", "ficha de EPI gerada em PDF"),
        ("USUARIO", "usuário SEGURANCA.TRABALHO criado"),
        ("IMPORTACAO", "1.290 registros de troca importados de planilha"),
    ]
    for i in range(20):
        acao, detalhe = random.choice(acoes)
        login, id_usuario = random.choice([("ADMIN", 1)] + list(OPERADORES.values()))
        momento = HOJE - timedelta(days=random.randint(0, 25), hours=random.randint(0, 10))
        cur.execute(
            "INSERT INTO log_auditoria (usuario_id, login, acao, detalhe, ip, data_hora) "
            "VALUES (?,?,?,?,?,?)",
            (id_usuario, login, acao, detalhe, "192.168.0.%d" % random.randint(20, 90),
             carimbo(momento)))

    # --- PIN de recebimento: TODO MUNDO, e com valor conhecido.
    # Em uso real cada pessoa escolhe o próprio PIN e mais ninguém sabe qual é.
    # Aqui é o contrário de propósito: quem abre a demonstração precisa
    # conseguir concluir uma retirada até o fim, e a confirmação é o último
    # passo dela. Sem um PIN publicado, a tela principal trava no visitante.
    for planta in PLANTAS:
        for func_id, _nome, _setor in por_planta[planta]:
            cur.execute(
                "INSERT OR IGNORE INTO pins_funcionario (funcionario_id, pin_hash, criado_em) "
                "VALUES (?,?,?)",
                (func_id, gerar_hash(PIN_DEMO),
                 carimbo(HOJE - timedelta(days=random.randint(20, 200)))))

    conexao.commit()
    print("Banco de demonstração: %s" % BANCO)
    for tabela in ("funcionarios", "epis", "entregas", "trocas_importadas",
                   "historico_estoque", "transferencias_estoque", "usuarios",
                   "log_auditoria", "pins_funcionario"):
        print("   %-24s %d" % (tabela, conexao.execute("SELECT COUNT(*) FROM %s" % tabela).fetchone()[0]))
    conexao.close()


if __name__ == "__main__":
    main()
