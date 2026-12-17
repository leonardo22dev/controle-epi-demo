"""PIN de confirmação do colaborador — a prova de que quem recebeu o EPI
assentiu com o recebimento.

Substitui a confirmação por rosto que existia antes no Lançamento. O rosto
passou a ter o papel de IDENTIFICAR (puxar o nome de quem está no balcão); o
PIN é que confirma. A troca importa pra NR-06: reconhecimento facial é
passivo — basta a pessoa estar na frente da câmera, inclusive de costas pro
que está sendo entregue —, enquanto digitar o PIN é um ato deliberado de
quem recebe.

Decisões tomadas com o usuário (13/11/2026):
  - PIN de 4 dígitos, pensado pra tela sensível ao toque e mão suja.
  - Sem PIN correto NÃO lança. A confirmação é obrigatória.
  - O PIN nasce no uso: na primeira entrega, a própria pessoa cria ali.
  - Quem pode editar funcionários pode redefinir (apagar) o PIN de alguém.

Quatro dígitos são só 10.000 combinações, então o bloqueio por tentativas
não é um detalhe — é o que separa "confirmação" de "qualquer um chuta o PIN
do colega". Daí MAX_TENTATIVAS: errou demais, trava até alguém do RH
redefinir. O hash é PBKDF2 (mesmo esquema das senhas de usuário do sistema),
então nem o administrador consegue LER o PIN de alguém; só apagar.
"""
from datetime import datetime

from werkzeug.security import check_password_hash

from .security import gerar_hash

TAMANHO_PIN = 4
MAX_TENTATIVAS = 5

# Situações possíveis, devolvidas por situacao() e verificar().
SEM_PIN = "sem_pin"
OK = "ok"
ERRADO = "errado"
BLOQUEADO = "bloqueado"


def validar_formato(pin):
    """None se o PIN serve; senão, a mensagem de erro pra mostrar na tela."""
    pin = (pin or "").strip()
    if not pin:
        return "Digite o PIN."
    if len(pin) != TAMANHO_PIN or not pin.isdigit():
        return f"O PIN tem que ter exatamente {TAMANHO_PIN} dígitos numéricos."
    # Sequências óbvias são o primeiro chute de quem quer confirmar no lugar
    # do colega, e com 4 dígitos não sobra margem pra desperdiçar com elas.
    if len(set(pin)) == 1:
        return "Escolha um PIN que não seja o mesmo dígito repetido."
    if pin in ("1234", "4321", "0123", "3210"):
        return "Esse PIN é fácil demais de adivinhar. Escolha outro."
    return None


def _registro(db, funcionario_id):
    return db.execute(
        "SELECT pin_hash, tentativas_erradas, bloqueado_em FROM pins_funcionario WHERE funcionario_id=?",
        (funcionario_id,),
    ).fetchone()


def situacao(db, funcionario_id):
    """SEM_PIN, BLOQUEADO ou OK — sem verificar PIN nenhum. Usado pela tela
    de Lançamento pra saber se pede "crie seu PIN" ou "digite seu PIN", e
    pela listagem de Funcionários pra mostrar a coluna de situação."""
    registro = _registro(db, funcionario_id)
    if registro is None:
        return SEM_PIN
    if registro["bloqueado_em"]:
        return BLOQUEADO
    return OK


def definir(db, funcionario_id, pin):
    """Grava (ou regrava) o PIN e zera tentativas/bloqueio. Quem chama já
    validou o formato e faz o commit. Não devolve nada: um PIN definido é
    sempre um PIN válido, porque o formato foi checado antes."""
    agora = datetime.now().strftime("%d/%m/%Y %H:%M")
    db.execute(
        "INSERT INTO pins_funcionario (funcionario_id, pin_hash, criado_em, tentativas_erradas, bloqueado_em) "
        "VALUES (?,?,?,0,NULL) "
        "ON CONFLICT(funcionario_id) DO UPDATE SET pin_hash=excluded.pin_hash, "
        "criado_em=excluded.criado_em, tentativas_erradas=0, bloqueado_em=NULL",
        (funcionario_id, gerar_hash(pin), agora),
    )


def limpar(db, funcionario_id):
    """Redefinição: apaga o PIN pra que a pessoa crie outro na próxima
    entrega. Devolve True se existia algum. Quem chama faz o commit.

    Apagar em vez de sortear um PIN temporário é deliberado: ninguém, nem
    quem redefiniu, chega a saber o PIN de ninguém em momento algum."""
    cursor = db.execute("DELETE FROM pins_funcionario WHERE funcionario_id=?", (funcionario_id,))
    return cursor.rowcount > 0


def verificar(db, funcionario_id, pin):
    """Confere o PIN. Devolve (situacao, tentativas_restantes).

    Em SEM_PIN e BLOQUEADO, tentativas_restantes é 0 — não há o que tentar.
    Só grava no banco quando algo muda (erro ou desbloqueio de contador);
    quem chama faz o commit.
    """
    registro = _registro(db, funcionario_id)
    if registro is None:
        return SEM_PIN, 0
    if registro["bloqueado_em"]:
        return BLOQUEADO, 0

    if check_password_hash(registro["pin_hash"], (pin or "").strip()):
        if registro["tentativas_erradas"]:
            # Acertou: o contador de erros volta a zero, senão erros de dias
            # diferentes se somariam e travariam quem nunca errou duas vezes
            # seguidas.
            db.execute(
                "UPDATE pins_funcionario SET tentativas_erradas=0 WHERE funcionario_id=?",
                (funcionario_id,),
            )
        return OK, MAX_TENTATIVAS

    tentativas = registro["tentativas_erradas"] + 1
    if tentativas >= MAX_TENTATIVAS:
        db.execute(
            "UPDATE pins_funcionario SET tentativas_erradas=?, bloqueado_em=? WHERE funcionario_id=?",
            (tentativas, datetime.now().strftime("%d/%m/%Y %H:%M"), funcionario_id),
        )
        return BLOQUEADO, 0

    db.execute(
        "UPDATE pins_funcionario SET tentativas_erradas=? WHERE funcionario_id=?",
        (tentativas, funcionario_id),
    )
    return ERRADO, MAX_TENTATIVAS - tentativas
