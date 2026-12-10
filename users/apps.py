import logging

from django.apps import AppConfig

logger = logging.getLogger(__name__)


class UsersConfig(AppConfig):
    name = 'users'

    def ready(self):
        from . import signals
        signals.enregistrer()

        try:
            import oracle_sync
            oracle_sync.register_oracle_sync_signals()
        except Exception:
            logger.exception("Synchronisation Oracle désactivée : erreur au chargement de oracle_sync.")
