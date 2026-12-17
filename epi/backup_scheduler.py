"""Backup automático rodando dentro do próprio processo Flask, em background
— complementa (não substitui) o backup_db.py standalone documentado no
DEPLOY.md pro Task Scheduler do Windows. Ter os dois é redundância boa: se
alguém esquecer de configurar o Task Scheduler na VM, o backup ainda roda
sozinho a partir do momento em que o serviço (NSSM/waitress) sobe.

Controlado por config: BACKUP_AUTOMATICO_ATIVO (liga/desliga),
BACKUP_INTERVALO_HORAS, BACKUP_DIR, BACKUP_RETENCAO_DIAS.
"""
import logging
import threading
import time

logger = logging.getLogger(__name__)

_agendador_iniciado = False
_trava = threading.Lock()


def iniciar_agendador(app):
    """Chamar uma vez em create_app(). Idempotente e thread-safe — evita
    subir duas threads se create_app() for chamado mais de uma vez no mesmo
    processo (ex.: testes)."""
    global _agendador_iniciado
    if not app.config.get("BACKUP_AUTOMATICO_ATIVO"):
        return

    with _trava:
        if _agendador_iniciado:
            return
        _agendador_iniciado = True

    intervalo_segundos = max(app.config.get("BACKUP_INTERVALO_HORAS", 24), 1) * 3600
    caminho_banco = app.config["DATABASE_PATH"]
    pasta_backup = app.config.get("BACKUP_DIR", "backups")
    retencao_dias = app.config.get("BACKUP_RETENCAO_DIAS", 30)

    def loop():
        import backup_db  # import tardio: evita custo/efeito colateral se o backup automático estiver desligado

        # Espera um pouco antes do primeiro backup, só pra não competir com o
        # boot do app; depois disso, um backup a cada `intervalo_segundos`.
        time.sleep(min(intervalo_segundos, 120))
        while True:
            try:
                ok = backup_db.fazer_backup(caminho_banco, pasta_backup)
                if ok:
                    backup_db.podar_backups_antigos(pasta_backup, retencao_dias)
            except Exception:
                logger.exception("Falha no backup automático agendado")
            time.sleep(intervalo_segundos)

    threading.Thread(target=loop, name="backup-agendado", daemon=True).start()
    app.logger.info(
        "Backup automático ativado: a cada %sh, pasta '%s', retenção %sd.",
        app.config.get("BACKUP_INTERVALO_HORAS", 24), pasta_backup, retencao_dias,
    )
