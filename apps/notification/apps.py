import os
import logging
from django.apps import AppConfig

logger = logging.getLogger("pulse.notification")

# Module-level flag consumed by the push task
_push_enabled = False


class NotificationConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.notification"
    verbose_name = "Push Notifications"

    def ready(self):
        global _push_enabled
        import firebase_admin
        from firebase_admin import credentials

        cred_path = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS")
        if not cred_path or not os.path.exists(cred_path):
            logger.warning("Firebase credentials not configured — push disabled")
            _push_enabled = False
            return
        if not firebase_admin._apps:
            try:
                cred = credentials.Certificate(cred_path)
                firebase_admin.initialize_app(cred)
                _push_enabled = True
                logger.info("Firebase initialized successfully")
            except (ValueError, IOError) as e:
                logger.warning(f"Firebase init failed: {e} — push disabled")
                _push_enabled = False
