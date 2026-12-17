"""Entrypoint de produção — chamado pelo serviço Windows (NSSM) via:
    venv\\Scripts\\python.exe wsgi.py
Serve com Waitress em 127.0.0.1 (nunca 0.0.0.0); o cloudflared repassa o
tráfego público até essa porta local."""
from config import ProdConfig
from epi import create_app
from waitress import serve

app = create_app(ProdConfig)

if __name__ == "__main__":
    serve(app, host="127.0.0.1", port=app.config["PORT"], threads=4)
