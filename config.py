import os

from dotenv import load_dotenv

load_dotenv()


class Config:
    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-insecure-change-me")
    DATABASE_PATH = os.environ.get("DATABASE_PATH", "gestao_epi.db")

    # Cadastro de digitais do IdBioTeste (app .NET separado, dono da
    # biometria). O EPI so LE este arquivo. Configuravel porque hoje o app
    # mora em Downloads, pasta volatil: mover o app nao deve exigir mexer
    # em codigo.
    # Como o colaborador confirma que recebeu o EPI:
    #   "digital" -> encosta o dedo (conferido pelo servidor)
    #   "pin"     -> digita o PIN de 4 digitos
    # Quem nao tem digital vinculada cai no PIN mesmo no modo "digital" —
    # senao trocar o modo deixaria sem receber EPI todo mundo que ainda
    # nao foi cadastrado no IdBioTeste.
    CONFIRMACAO_ENTREGA = os.environ.get("CONFIRMACAO_ENTREGA", "digital")

    # Segredo compartilhado com a ponte de biometria de cada estacao.
    # E o que permite conferir digital com o servidor noutra maquina: a
    # ponte assina o veredito e o servidor confere a assinatura, em vez
    # de acreditar no navegador. Precisa ser IGUAL nos dois lados.
    # Vazio = caminho desligado (o servidor recusa, nunca aceita sem
    # conferir).
    PONTE_SEGREDO = os.environ.get("PONTE_SEGREDO", "")

    IDBIO_CADASTROS_JSON = os.environ.get(
        "IDBIO_CADASTROS_JSON",
        os.path.join(os.path.expanduser("~"), "Downloads", "IdBioTeste",
                     "IdBioTeste", "cadastros.json"),
    )
    SESSION_LIFETIME_HOURS = int(os.environ.get("SESSION_LIFETIME_HOURS", "4"))
    PORT = int(os.environ.get("PORT", "8000"))
    LOG_LEVEL = os.environ.get("LOG_LEVEL", "INFO")

    # Cobre o upload de planilha Excel de funcionários (import em massa)
    MAX_CONTENT_LENGTH = 5 * 1024 * 1024

    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"

    DEBUG = False

    # Backup automático rodando dentro do próprio processo Flask (além do
    # backup_db.py standalone, que continua funcionando via Task Scheduler
    # como alternativa/complemento). Desligado por padrão em dev.
    BACKUP_AUTOMATICO_ATIVO = os.environ.get("BACKUP_AUTOMATICO_ATIVO", "0") == "1"
    BACKUP_INTERVALO_HORAS = int(os.environ.get("BACKUP_INTERVALO_HORAS", "24"))
    BACKUP_DIR = os.environ.get("BACKUP_DIR", "backups")
    BACKUP_RETENCAO_DIAS = int(os.environ.get("BACKUP_RETENCAO_DIAS", "30"))


class DevConfig(Config):
    """Uso local (app.py). Sem HTTPS real, então cookie Secure ficaria descartado
    pelo navegador — desligado só aqui, nunca em produção."""
    SESSION_COOKIE_SECURE = False
    WTF_CSRF_SSL_STRICT = False


class ProdConfig(Config):
    """Uso atrás do Cloudflare Tunnel (wsgi.py). O ProxyFix (epi/__init__.py) marca
    a request como segura a partir do X-Forwarded-Proto que o Cloudflare injeta,
    então o cookie Secure funciona normalmente para quem acessa via HTTPS público."""
    SESSION_COOKIE_SECURE = True
    WTF_CSRF_SSL_STRICT = True
    # Em produção já vale a pena por padrão, mesmo que o .env não defina nada
    # (quem não quiser, desliga explicitamente com BACKUP_AUTOMATICO_ATIVO=0).
    BACKUP_AUTOMATICO_ATIVO = os.environ.get("BACKUP_AUTOMATICO_ATIVO", "1") == "1"
