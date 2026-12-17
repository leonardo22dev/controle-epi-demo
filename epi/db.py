"""Camada de banco de dados. Mesmo schema/lógica de migração do sistema
desktop (sistema_epi.py), portados quase verbatim, mais:
  - PRAGMAs de concorrência (WAL/busy_timeout/synchronous) em toda conexão;
  - conexão reaproveitada durante o request via flask.g (get_db), em vez de
    abrir/fechar uma conexão nova a cada chamada;
  - tabela log_auditoria, usada a partir do hardening (M5).
"""
import json
import sqlite3

from flask import current_app, g

from .constants import ACOES, MODULOS_GLOBAIS, MODULOS_PLANTA, PLANTAS, permissoes_vazias
from .security import gerar_hash


def _conectar(caminho_banco):
    conn = sqlite3.connect(caminho_banco, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


def obter_conexao():
    """Conexão avulsa, fora do contexto de request (ex.: script de backup)."""
    return _conectar(current_app.config["DATABASE_PATH"])


def get_db():
    """Conexão única por request, fechada automaticamente no teardown."""
    if "db" not in g:
        g.db = _conectar(current_app.config["DATABASE_PATH"])
    return g.db


def _fechar_conexao(_e=None):
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def init_db(caminho_banco):
    """Cria as tabelas se não existirem e migra bancos antigos do sistema
    desktop sem apagar nenhum dado. Idempotente — seguro rodar a cada boot."""
    conn = _conectar(caminho_banco)
    cursor = conn.cursor()

    cursor.execute('''CREATE TABLE IF NOT EXISTS epis
        (id INTEGER PRIMARY KEY AUTOINCREMENT, codigo_barras TEXT, nome TEXT, ca TEXT,
         estoque INTEGER, validade_meses INTEGER DEFAULT 0)''')
    cursor.execute('''CREATE TABLE IF NOT EXISTS funcionarios
        (id INTEGER PRIMARY KEY AUTOINCREMENT, nome TEXT UNIQUE, funcao TEXT, setor TEXT)''')
    cursor.execute('''CREATE TABLE IF NOT EXISTS entregas
        (id INTEGER PRIMARY KEY AUTOINCREMENT, funcionario TEXT, setor TEXT, epi_nome TEXT,
         ca TEXT, data TEXT, qtd_entregue INTEGER)''')
    cursor.execute('''CREATE TABLE IF NOT EXISTS historico_estoque
        (id INTEGER PRIMARY KEY AUTOINCREMENT, epi_id INTEGER, qtd_entrada INTEGER,
         data_entrada TEXT, nf TEXT)''')

    # --- TRANSFERÊNCIAS DE ESTOQUE entre plantas — registro estruturado,
    # mesmo espírito do historico_estoque (não é log de auditoria genérico,
    # é dado de negócio: quanto saiu de onde, foi pra onde, de qual EPI).
    cursor.execute('''CREATE TABLE IF NOT EXISTS transferencias_estoque
        (id INTEGER PRIMARY KEY AUTOINCREMENT, epi_nome TEXT, codigo_barras TEXT, tamanho TEXT,
         planta_origem TEXT, planta_destino TEXT, quantidade INTEGER, data TEXT,
         usuario_id INTEGER, login TEXT)''')

    # --- BASE DE TROCAS IMPORTADA de planilha ---
    # Última entrega de um EPI que aconteceu ANTES deste sistema (ou fora
    # dele, na planilha de controle da planta). Fica numa tabela à parte, e
    # não em "entregas", de propósito: entrega lançada aqui baixa estoque,
    # registra quem lançou e como o recebimento foi verificado, e entra na
    # ficha assinada do funcionário. Nada disso existe numa linha vinda de
    # planilha, e inventar esses dados na ficha seria falsear documento de
    # NR-06. O módulo TROCAS, que só precisa saber QUANDO foi a última
    # entrega pra calcular o vencimento, lê as duas fontes.
    # UNIQUE: uma linha por pessoa+EPI+planta — reimportar a planilha
    # atualiza a data em vez de empilhar histórico.
    cursor.execute('''CREATE TABLE IF NOT EXISTS trocas_importadas
        (id INTEGER PRIMARY KEY AUTOINCREMENT, funcionario TEXT NOT NULL, epi_nome TEXT NOT NULL,
         planta TEXT NOT NULL, data TEXT NOT NULL, origem TEXT, importado_em TEXT NOT NULL,
         login TEXT, UNIQUE(funcionario, epi_nome, planta))''')

    def coluna_existe(tabela, coluna):
        cursor.execute(f"PRAGMA table_info({tabela})")
        return coluna in [c[1] for c in cursor.fetchall()]

    if not coluna_existe("epis", "tamanho"):
        cursor.execute("ALTER TABLE epis ADD COLUMN tamanho TEXT")
    if not coluna_existe("entregas", "tamanho"):
        cursor.execute("ALTER TABLE entregas ADD COLUMN tamanho TEXT")

    # --- CONFIRMAÇÃO POR ROSTO no Lançamento — registrada na própria
    # entrega como prova de que a pessoa que recebeu o EPI foi verificada
    # por reconhecimento facial na hora (não trava o lançamento se a câmera
    # falhar ou o funcionário não tiver rosto cadastrado: fica NULL nesse
    # caso, mesma cautela adotada pra biometria/digital).
    if not coluna_existe("entregas", "confirmado_por"):
        cursor.execute("ALTER TABLE entregas ADD COLUMN confirmado_por TEXT")
    if not coluna_existe("entregas", "confirmacao_distancia"):
        cursor.execute("ALTER TABLE entregas ADD COLUMN confirmacao_distancia REAL")

    # --- QUEM LANÇOU E QUANDO ---
    # "data" é a data da ENTREGA, que quem lança pode escolher (e retroagir)
    # no formulário. "lancado_em" é o carimbo de quando o registro foi criado
    # de fato, gravado pelo servidor e não editável — as duas podem divergir
    # de propósito (lançamento feito no dia seguinte, por exemplo), e é
    # justamente essa diferença que importa numa auditoria.
    # Entregas anteriores a esta mudança ficam com NULL: não dá pra
    # reconstruir quem lançou, e inventar um responsável seria pior do que
    # mostrar "não registrado".
    for coluna, tipo in (
        ("lancado_por_id", "INTEGER"),
        ("lancado_por", "TEXT"),
        ("lancado_em", "TEXT"),
        ("identificado_por", "TEXT"),
        ("identificacao_distancia", "REAL"),
        # Agrupa as entregas confirmadas por UM mesmo PIN: quando a pessoa
        # leva varios EPIs de uma vez, ela digita o PIN uma vez so, e as
        # linhas precisam registrar que houve uma confirmacao, nao N.
        ("retirada_id", "TEXT"),
    ):
        if not coluna_existe("entregas", coluna):
            cursor.execute(f"ALTER TABLE entregas ADD COLUMN {coluna} {tipo}")

    # --- PIN DO COLABORADOR ---
    # Confirmação de recebimento de EPI: antes era o rosto que confirmava uma
    # pessoa já escolhida à mão; agora o rosto IDENTIFICA quem é, e o PIN
    # digitado pela própria pessoa é que confirma o recebimento. A diferença
    # importa pra NR-06: reconhecimento facial é passivo (a pessoa só precisa
    # estar na frente da câmera), digitar o PIN é um ato deliberado de quem
    # está recebendo.
    # Guardado como hash (PBKDF2, mesmo esquema das senhas de usuário) — nem
    # o administrador consegue ler o PIN de alguém, só apagar pra que a
    # pessoa crie outro.
    # --- VINCULO COM O IdBioTeste ---
    # O IdBioTeste (app .NET separado) e o dono da biometria: e la que a
    # digital e cadastrada, e os templates vivem no cadastros.json dele. Os
    # dois sistemas tem cadastros de pessoas independentes e sem chave comum
    # ("leo" la nao e "LEONARDO DE OLIVEIRA BRITO" aqui), entao a ligacao e
    # feita uma vez, a mao, e guardada AQUI -- nunca no arquivo dele, que
    # este sistema so le.
    # UNIQUE nos dois lados: um cadastro de digital aponta pra uma pessoa so,
    # e cada funcionario tem no maximo um cadastro ligado.
    cursor.execute('''CREATE TABLE IF NOT EXISTS biometria_vinculos
        (id INTEGER PRIMARY KEY AUTOINCREMENT,
         cadastro_id INTEGER NOT NULL UNIQUE,
         funcionario_id INTEGER NOT NULL UNIQUE,
         nome_no_idbio TEXT, vinculado_em TEXT NOT NULL, login TEXT,
         FOREIGN KEY(funcionario_id) REFERENCES funcionarios(id))''')

    # COPIA DO TEMPLATE NO BANCO. O IdBioTeste continua sendo onde a digital
    # e cadastrada, mas o template precisa existir DO LADO DO SERVIDOR: em
    # producao o Flask roda numa VM atras do tunel, e o cadastros.json fica
    # na estacao do almoxarifado. Sem a copia, a identificacao nao funciona
    # na web. A copia e feita no momento do vinculo e refeita no botao
    # "Ressincronizar" (quando a pessoa recadastra o dedo).
    for coluna, tipo in (
        ("template", "TEXT"),
        ("qualidade", "INTEGER"),
        ("sincronizado_em", "TEXT"),
    ):
        if not coluna_existe("biometria_vinculos", coluna):
            cursor.execute(f"ALTER TABLE biometria_vinculos ADD COLUMN {coluna} {tipo}")

    # Desafios da conferencia por digital (ver epi/assinatura_ponte.py).
    # Nao e dado de negocio: e rascunho de segundos, usado pra impedir que um
    # veredito de conferencia seja forjado ou reaproveitado. Limpo sozinho.
    cursor.execute('''CREATE TABLE IF NOT EXISTS desafios_digital
        (nonce TEXT PRIMARY KEY, funcionario_id INTEGER NOT NULL,
         impressao_template TEXT NOT NULL, criado_em TEXT NOT NULL,
         expira_em TEXT NOT NULL, usado_em TEXT)''')

    cursor.execute('''CREATE TABLE IF NOT EXISTS pins_funcionario
        (id INTEGER PRIMARY KEY AUTOINCREMENT, funcionario_id INTEGER NOT NULL UNIQUE,
         pin_hash TEXT NOT NULL, criado_em TEXT NOT NULL,
         tentativas_erradas INTEGER NOT NULL DEFAULT 0, bloqueado_em TEXT,
         FOREIGN KEY(funcionario_id) REFERENCES funcionarios(id))''')

    # --- MIGRAÇÃO DE PLANTAS ---
    # SQLite não permite ALTER de UNIQUE existente, então a tabela epis precisa
    # ser recriada pra trocar o UNIQUE de "codigo_barras" sozinho para
    # "codigo_barras + planta" (mesmo código pode existir em plantas diferentes,
    # cada uma com seu próprio saldo de estoque).
    if not coluna_existe("epis", "planta"):
        cursor.execute("ALTER TABLE epis RENAME TO epis_old")
        cursor.execute('''CREATE TABLE epis
            (id INTEGER PRIMARY KEY AUTOINCREMENT, codigo_barras TEXT, nome TEXT, ca TEXT,
             estoque INTEGER, validade_meses INTEGER DEFAULT 0, tamanho TEXT, planta TEXT,
             UNIQUE(codigo_barras, planta))''')
        cursor.execute('''INSERT INTO epis (id, codigo_barras, nome, ca, estoque, validade_meses, tamanho, planta)
            SELECT id, codigo_barras, nome, ca, estoque, validade_meses, tamanho, ? FROM epis_old''', (PLANTAS[0],))
        cursor.execute("DROP TABLE epis_old")

    if not coluna_existe("entregas", "planta"):
        cursor.execute("ALTER TABLE entregas ADD COLUMN planta TEXT")
        cursor.execute("UPDATE entregas SET planta = ? WHERE planta IS NULL", (PLANTAS[0],))

    # --- ADMISSÃO / DESLIGAMENTO de funcionário ---
    if not coluna_existe("funcionarios", "data_admissao"):
        cursor.execute("ALTER TABLE funcionarios ADD COLUMN data_admissao TEXT")
    if not coluna_existe("funcionarios", "ativo"):
        # Quem já estava cadastrado continua ativo — o conceito de desligado
        # é novo, não existia antes dessa coluna existir.
        cursor.execute("ALTER TABLE funcionarios ADD COLUMN ativo INTEGER DEFAULT 1")
        cursor.execute("UPDATE funcionarios SET ativo = 1 WHERE ativo IS NULL")
    if not coluna_existe("funcionarios", "data_desligamento"):
        cursor.execute("ALTER TABLE funcionarios ADD COLUMN data_desligamento TEXT")

    # --- USUÁRIOS (login, permissões por módulo) ---
    cursor.execute('''CREATE TABLE IF NOT EXISTS usuarios
        (id INTEGER PRIMARY KEY AUTOINCREMENT, login TEXT UNIQUE, senha_hash TEXT,
         is_admin INTEGER DEFAULT 0, permissoes TEXT)''')

    # --- AUDITORIA (login OK/falho, criação/edição/exclusão de usuário,
    # alteração de permissões) — usada a partir do hardening (M5).
    cursor.execute('''CREATE TABLE IF NOT EXISTS log_auditoria
        (id INTEGER PRIMARY KEY AUTOINCREMENT, usuario_id INTEGER, login TEXT,
         acao TEXT, detalhe TEXT, ip TEXT, data_hora TEXT)''')

    # --- BIOMETRIA (identificação do funcionário no Lançamento via leitor
    # USB Control iD) — 1 digital cadastrada por funcionário. O "template" é o
    # dado proprietário devolvido pelo SDK do leitor (não uma imagem), gerado
    # a partir do dedo escaneado; guardado como BLOB opaco, nunca reconstruído
    # em imagem. Dado sensível (LGPD art. 5º, II) — exige consentimento
    # explícito no cadastro (guardado junto) e é apagado automaticamente ao
    # desligar o funcionário (ver funcionarios.desligar).
    cursor.execute('''CREATE TABLE IF NOT EXISTS biometrias
        (id INTEGER PRIMARY KEY AUTOINCREMENT, funcionario_id INTEGER NOT NULL UNIQUE,
         template TEXT NOT NULL, planta_cadastro TEXT, data_cadastro TEXT,
         consentimento_data TEXT NOT NULL,
         FOREIGN KEY(funcionario_id) REFERENCES funcionarios(id))''')

    # --- ROSTO (reconhecimento facial pra identificação no Lançamento,
    # via câmera do navegador — face-api.js, tudo processado no cliente,
    # sem servidor/hardware nenhum). "descritor" é o vetor de 128 números
    # que representa o rosto (não uma imagem — não dá pra reconstruir a
    # foto a partir dele), usado pra comparar distância euclidiana contra
    # o rosto ao vivo da câmera. "foto" é opcional, só de referência visual
    # pro admin conferir o cadastro. Dado sensível (LGPD art. 5º, II, mesma
    # categoria da digital) — exige consentimento e é apagado no
    # desligamento, mesma regra de biometrias.
    cursor.execute('''CREATE TABLE IF NOT EXISTS rostos
        (id INTEGER PRIMARY KEY AUTOINCREMENT, funcionario_id INTEGER NOT NULL UNIQUE,
         descritor TEXT NOT NULL, foto TEXT, data_cadastro TEXT NOT NULL,
         consentimento_data TEXT NOT NULL,
         FOREIGN KEY(funcionario_id) REFERENCES funcionarios(id))''')

    # --- ASSINATURA (coletada no celular de quem está logado como admin/RH,
    # na hora de entregar o EPI — a pessoa entrega o funcionário assina
    # direto na tela do sistema, dentro da sessão logada. Reaproveitada em
    # toda Ficha de EPI impressa depois, sem precisar assinar em papel a
    # cada entrega). Ao contrário da biometria, NÃO é apagada no
    # desligamento: é prova de recebimento de EPI (NR-06), tem valor de
    # registro mesmo depois que o funcionário sai da empresa.
    cursor.execute('''CREATE TABLE IF NOT EXISTS assinaturas
        (id INTEGER PRIMARY KEY AUTOINCREMENT, funcionario_id INTEGER NOT NULL UNIQUE,
         imagem TEXT NOT NULL, data_assinatura TEXT NOT NULL,
         FOREIGN KEY(funcionario_id) REFERENCES funcionarios(id))''')

    # --- VÍNCULOS (histórico de admissão/desligamento) — funcionarios.
    # data_admissao/data_desligamento sempre refletiram só o vínculo MAIS
    # RECENTE (reativar() sobrescrevia a data de admissão antiga sem deixar
    # rastro). Quando a mesma pessoa é desligada e volta a trabalhar depois,
    # isso perdia a data de admissão original e misturava as entregas dos
    # dois períodos na mesma Ficha de EPI. Esta tabela guarda 1 linha por
    # período de vínculo (admissão -> desligamento, ou NULL enquanto ativo),
    # assim cada readmissão vira um período novo e separável nas fichas.
    cursor.execute('''CREATE TABLE IF NOT EXISTS vinculos
        (id INTEGER PRIMARY KEY AUTOINCREMENT, funcionario_id INTEGER NOT NULL,
         data_admissao TEXT NOT NULL, data_desligamento TEXT,
         FOREIGN KEY(funcionario_id) REFERENCES funcionarios(id))''')

    # Backfill: quem já tinha cadastro antes dessa tabela existir ganha 1
    # vínculo retroativo com a data_admissao/data_desligamento que já tinha
    # em funcionarios — sem isso, o histórico de quem nunca foi desligado
    # (a imensa maioria) apareceria vazio nas fichas.
    cursor.execute(
        "SELECT id, data_admissao, data_desligamento FROM funcionarios "
        "WHERE id NOT IN (SELECT DISTINCT funcionario_id FROM vinculos)"
    )
    for func_id, data_admissao, data_desligamento in cursor.fetchall():
        cursor.execute(
            "INSERT INTO vinculos (funcionario_id, data_admissao, data_desligamento) VALUES (?,?,?)",
            (func_id, data_admissao or "", data_desligamento),
        )

    # --- CA: vencimento + documento anexado (certificado de aprovação do
    # EPI) — mostrado/baixável no cadastro do estoque. Documento guardado em
    # disco (não no banco) pelo mesmo motivo de sempre: pode ser um PDF
    # grande, e o banco não deveria carregar esse peso.
    if not coluna_existe("epis", "vencimento_ca"):
        cursor.execute("ALTER TABLE epis ADD COLUMN vencimento_ca TEXT")
    if not coluna_existe("epis", "documento_ca"):
        cursor.execute("ALTER TABLE epis ADD COLUMN documento_ca TEXT")

    # Garante ao menos 1 administrador. Banco novo (vazio): já cria com hash
    # salgado. Banco migrado do sistema desktop: essa condição nunca dispara
    # (o admin "SEGURANCA" já existe, com hash legado) — o hash dele é
    # migrado sozinho no primeiro login (ver epi/security.py).
    cursor.execute("SELECT COUNT(*) FROM usuarios")
    if cursor.fetchone()[0] == 0:
        cursor.execute(
            "INSERT INTO usuarios (login, senha_hash, is_admin, permissoes) VALUES (?,?,?,?)",
            ("SEGURANCA", gerar_hash("#ST123@"), 1, json.dumps(permissoes_vazias())),
        )

    _migrar_permissoes_por_planta(cursor)
    _migrar_modulo_transferencias(cursor)

    conn.commit()
    conn.close()


def _migrar_permissoes_por_planta(cursor):
    """Formato antigo de `permissoes`: {modulo: {acao: bool}}, igual pra
    qualquer planta. Formato novo: {"global": {...}, "plantas": {planta: {...}}}
    — permite dar acesso (e nível de permissão) diferente por planta.

    Migração: o módulo FUNCIONÁRIOS (global) vira "global" direto. Os 5
    módulos ligados a planta viram a permissão da planta PLANTAS[0] (Matriz) —
    mesmo critério já usado quando as plantas foram introduzidas no estoque
    (tudo que existia antes vira Matriz por padrão; o admin ajusta manualmente
    quais outras plantas cada usuário deve acessar). Só cria a entrada da
    Matriz se o usuário tinha alguma permissão True nesses módulos — usuário
    sem nenhum acesso continua sem nenhuma planta atribuída."""
    cursor.execute("SELECT id, permissoes FROM usuarios")
    linhas = cursor.fetchall()
    for usuario_id, permissoes_json in linhas:
        antigo = json.loads(permissoes_json) if permissoes_json else {}
        if "global" in antigo and "plantas" in antigo:
            continue  # já está no formato novo

        novo = permissoes_vazias()
        novo["global"]["FUNCIONÁRIOS"] = antigo.get(
            "FUNCIONÁRIOS", {a: False for a in ACOES}
        )

        # TRANSFERÊNCIAS fica de fora: ele não existia no formato antigo, não
        # há nada pra converter, e deixar a chave ausente é o que faz
        # _migrar_modulo_transferencias (que roda logo depois) semeá-la a
        # partir do ESTOQUE. Criá-la aqui, toda em False, faria aquela
        # migração pular o usuário e ele ficaria sem transferir.
        modulos_do_formato_antigo = [m for m in MODULOS_PLANTA if m != "TRANSFERÊNCIAS"]
        grade_planta = {m: antigo.get(m, {a: False for a in ACOES}) for m in modulos_do_formato_antigo}
        tinha_algum_acesso = any(grade_planta[m][a] for m in modulos_do_formato_antigo for a in ACOES)
        if tinha_algum_acesso:
            novo["plantas"][PLANTAS[0]] = grade_planta

        cursor.execute("UPDATE usuarios SET permissoes=? WHERE id=?", (json.dumps(novo), usuario_id))


def _migrar_modulo_transferencias(cursor):
    """TRANSFERÊNCIAS nasceu depois que os usuários já estavam cadastrados, e
    um módulo que ninguém tem marcado é um módulo que ninguém pode usar —
    todo mundo ficaria sem transferir até um admin reabrir usuário por
    usuário.

    Então a permissão nova é semeada a partir da que já existia: em cada
    planta, quem podia EDITAR o estoque passa a poder enviar transferência
    daquela planta, e quem só via o estoque só vê o histórico. É o que o
    admin já tinha decidido pra aquela pessoa naquela planta — a regra antiga
    é que exigia a permissão também na planta de destino e, na prática,
    travava a transferência pra todo mundo.

    Roda uma vez por grade de planta: a presença da chave "TRANSFERÊNCIAS"
    marca que já foi semeada, então um admin que depois DESMARCAR tudo não vê
    a permissão voltar sozinha no próximo boot.
    """
    cursor.execute("SELECT id, permissoes FROM usuarios")
    for usuario_id, permissoes_json in cursor.fetchall():
        permissoes = json.loads(permissoes_json) if permissoes_json else permissoes_vazias()
        grades = permissoes.get("plantas", {})
        mudou = False
        for grade in grades.values():
            if "TRANSFERÊNCIAS" in grade:
                continue
            estoque = grade.get("ESTOQUE", {})
            grade["TRANSFERÊNCIAS"] = {
                "ver": bool(estoque.get("ver", False)),
                "editar": bool(estoque.get("editar", False)),
                "excluir": False,
            }
            mudou = True
        if mudou:
            cursor.execute(
                "UPDATE usuarios SET permissoes=? WHERE id=?",
                (json.dumps(permissoes), usuario_id),
            )


def init_app(app):
    app.teardown_appcontext(_fechar_conexao)
    with app.app_context():
        init_db(app.config["DATABASE_PATH"])
