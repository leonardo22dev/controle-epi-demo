from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_login import LoginManager
from flask_wtf import CSRFProtect

login_manager = LoginManager()
login_manager.login_view = "auth.login"
login_manager.login_message = "Faça login para continuar."
login_manager.login_message_category = "erro"

csrf = CSRFProtect()

# Sem Redis: Waitress roda como processo único multi-thread, então o storage em
# memória do Flask-Limiter é compartilhado corretamente entre as threads.
limiter = Limiter(key_func=get_remote_address, storage_uri="memory://")
