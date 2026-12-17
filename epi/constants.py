# --- PLANTAS / UNIDADES (mesmos valores do sistema desktop) ---
PLANTAS = ["Matriz", "Filial 02", "Filial 03"]

# --- MÓDULOS E AÇÕES PARA CONTROLE DE PERMISSÃO DE USUÁRIOS ---
# A maioria dos módulos opera "dentro" de uma planta (o dado em si pertence a
# uma planta: estoque, lançamento, histórico, trocas, fichas) — pra esses, a
# permissão é concedida POR planta (um usuário pode editar ESTOQUE na Matriz
# e só ver na Filial 0102, por exemplo). FUNCIONÁRIOS é o único módulo global:
# o cadastro de funcionário é único pra empresa toda, não pertence a uma
# planta específica, então a permissão dele não é dividida por planta.
#
# TRANSFERÊNCIAS é módulo próprio, e não uma ação dentro de ESTOQUE, porque a
# permissão que ele representa é de outra natureza: "pode tirar material
# desta planta e mandar pra outra" é diferente de "pode cadastrar e corrigir
# o estoque desta planta". Separado, o almoxarife que só administra a Matriz
# consegue enviar material pras filiais sem ganhar poder de alterar o estoque
# delas. A permissão vale sobre a planta de ORIGEM:
#   ver     -> abre a tela de transferências daquela planta e vê o histórico
#   editar  -> envia material daquela planta pra qualquer outra
#   excluir -> não usado (transferência não se apaga; se foi errada, faz-se a
#              transferência de volta, e as duas ficam registradas)
# A planta de DESTINO não exige permissão: quem recebe só ganha saldo, a
# movimentação inteira fica registrada em transferencias_estoque (de onde,
# pra onde, quanto, quando, quem) e exigir permissão nas duas pontas era
# justamente o que travava a transferência pra todo mundo.
MODULOS_PLANTA = ["LANÇAMENTO", "HISTÓRICO", "FICHAS EPI", "ESTOQUE", "TRANSFERÊNCIAS", "TROCAS"]
MODULOS_GLOBAIS = ["FUNCIONÁRIOS"]
MODULOS = MODULOS_PLANTA + MODULOS_GLOBAIS
ACOES = ["ver", "editar", "excluir"]


def _grade_vazia(modulos):
    return {m: {a: False for a in ACOES} for m in modulos}


def permissoes_vazias():
    """Formato: {"global": {modulo: {acao: bool}}, "plantas": {planta: {modulo: {acao: bool}}}}.
    Um usuário é considerado "cadastrado"/atribuído a uma planta se ela aparece
    como chave em "plantas" (mesmo que a grade daquela planta ainda esteja
    toda em False) — é o admin quem decide quais plantas aparecem pro usuário
    ao montar o cadastro/edição de permissões."""
    return {"global": _grade_vazia(MODULOS_GLOBAIS), "plantas": {}}


# Itens da barra de navegação: (módulo, endpoint do blueprint, rótulo exibido,
# chave do ícone em epi/templates/_icones.html). "USUÁRIOS" fica de fora de
# propósito — é admin-only, checado via current_user.is_admin, não entra no
# dict de permissões (mesma regra do sistema desktop).
NAV_ITEMS = [
    ("LANÇAMENTO", "lancamento.index", "Lançamento", "lancamento"),
    ("HISTÓRICO", "historico.index", "Histórico", "historico"),
    ("FICHAS EPI", "fichas.index", "Fichas EPI", "fichas"),
    ("ESTOQUE", "estoque.index", "Estoque", "estoque"),
    ("FUNCIONÁRIOS", "funcionarios.index", "Pessoas", "funcionarios"),
    ("TROCAS", "trocas.index", "Trocas", "trocas"),
]
