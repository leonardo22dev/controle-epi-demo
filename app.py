"""Entrypoint de desenvolvimento local. Nunca usar em produção (sem HTTPS,
sem WSGI de produção) — produção usa wsgi.py com Waitress."""
from config import DevConfig
from epi import create_app

app = create_app(DevConfig)

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=app.config["PORT"], debug=False)
