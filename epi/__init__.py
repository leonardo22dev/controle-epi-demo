import logging
import os
from datetime import timedelta
from logging.handlers import TimedRotatingFileHandler

from flask import Flask, render_template
from flask_wtf.csrf import CSRFError
from werkzeug.middleware.proxy_fix import ProxyFix

from config import DevConfig, ProdConfig

from .auth import init_login_manager
from .backup_scheduler import iniciar_agendador
from .constants import NAV_ITEMS
from .db import init_app as init_db_app
from .extensions import csrf, limiter, login_manager
from .utils import carimbo_enxuto, data_br_para_iso


def create_app(config_object=None):
    app = Flask(__name__)

    if config_object is None:
        ambiente = os.environ.get("APP_ENV", "production").lower()
        config_object = DevConfig if ambiente == "development" else ProdConfig
    app.config.from_object(config_object)
    app.permanent_session_lifetime = timedelta(hours=app.config["SESSION_LIFETIME_HOURS"])

    # Confia em 1 hop de proxy (o cloudflared, na mesma VM) pra reconhecer
    # X-Forwarded-Proto/X-Forwarded-For — sem isso, atrás do túnel o Flask nunca
    # marca a request como HTTPS e o cookie de sessão (Secure) não gruda.
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    _configurar_logging(app)

    init_db_app(app)  # registra o teardown da conexão por request + roda init_db() uma vez no boot

    login_manager.init_app(app)
    init_login_manager(login_manager)
    csrf.init_app(app)
    limiter.init_app(app)

    _registrar_blueprints(app)
    iniciar_agendador(app)

    @app.context_processor
    def injetar_globais():
        return {"nav_items": NAV_ITEMS}

    # Filtro pra converter data dd/mm/aaaa (formato usado no banco/exibição)
    # pro formato ISO yyyy-mm-dd que <input type="date"> exige pra já vir
    # preenchido — sem precisar que toda view calcule isso na mão antes de
    # passar pro template.
    app.jinja_env.filters["data_br_para_iso"] = data_br_para_iso
    # Carimbo de lançamento sem repetir a data da entrega na mesma linha.
    app.jinja_env.filters["carimbo_enxuto"] = carimbo_enxuto

    @app.route("/sw.js")
    def service_worker():
        # Servido na raiz (não em /static/sw.js) de propósito: o escopo
        # padrão de um Service Worker é a pasta de onde ele foi servido — em
        # /static/ ele só controlaria /static/, e o PWA precisa dele
        # controlando o site inteiro. Cache-Control: no-cache garante que o
        # navegador sempre revalida esse arquivo específico (senão uma
        # atualização do Service Worker pode demorar dias pra chegar nos
        # usuários, por causa de cache HTTP normal do navegador).
        resposta = app.send_static_file("sw.js")
        resposta.headers["Service-Worker-Allowed"] = "/"
        resposta.headers["Cache-Control"] = "no-cache"
        return resposta

    @app.errorhandler(403)
    def erro_403(_e):
        return render_template("403.html"), 403

    @app.errorhandler(404)
    def erro_404(_e):
        return render_template("404.html"), 404

    @app.errorhandler(413)
    def erro_413(_e):
        return render_template("413.html"), 413

    @app.errorhandler(CSRFError)
    def erro_csrf(e):
        app.logger.warning("CSRF inválido/expirado: %s", e.description)
        return render_template("403.html"), 400

    @app.errorhandler(500)
    def erro_500(e):
        app.logger.exception("Erro interno: %s", e)
        return render_template("500.html"), 500

    return app


def _registrar_blueprints(app):
    from .blueprints.auth import bp as auth_bp
    from .blueprints.core import bp as core_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(core_bp)

    # Módulos de negócio — registrados conforme cada um é portado (M1-M4).
    from .blueprints.lancamento import bp as lancamento_bp
    from .blueprints.historico import bp as historico_bp
    from .blueprints.estoque import bp as estoque_bp
    from .blueprints.funcionarios import bp as funcionarios_bp
    from .blueprints.trocas import bp as trocas_bp
    from .blueprints.fichas import bp as fichas_bp
    from .blueprints.usuarios import bp as usuarios_bp

    app.register_blueprint(lancamento_bp, url_prefix="/lancamento")
    app.register_blueprint(historico_bp, url_prefix="/historico")
    app.register_blueprint(estoque_bp, url_prefix="/estoque")
    app.register_blueprint(funcionarios_bp, url_prefix="/funcionarios")
    app.register_blueprint(trocas_bp, url_prefix="/trocas")
    app.register_blueprint(fichas_bp, url_prefix="/fichas")
    app.register_blueprint(usuarios_bp, url_prefix="/usuarios")


def _configurar_logging(app):
    os.makedirs("logs", exist_ok=True)
    handler = TimedRotatingFileHandler("logs/app.log", when="midnight", backupCount=30, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    app.logger.addHandler(handler)
    app.logger.setLevel(app.config.get("LOG_LEVEL", "INFO"))
