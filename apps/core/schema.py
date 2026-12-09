"""Schema utilities for drf-spectacular."""

from drf_spectacular.openapi import AutoSchema


APP_TAG_MAP = {
    "identity": "Identity",
    "rbac": "RBAC",
    "intent": "Intents",
    "catalog": "Catalog",
    "offer": "Offers",
    "transaction": "Transactions",
    "notification": "Notifications",
    "analytics": "Analytics",
    "gifting": "Gifting",
    "subscription": "Subscriptions",
    "tracking": "Tracking",
    "core": "Health",
}


class PulseAutoSchema(AutoSchema):
    """Auto-tag views based on their Django app label."""

    def get_tags(self):
        """Return tags from explicit annotation or auto-derive from app label."""
        tags = super().get_tags()
        # If super() returned a meaningful tag (from @extend_schema), use it
        if tags and tags != [self._get_default_tag()]:
            return tags
        # Auto-tag from app module path: apps.<app_name>.views
        try:
            module = self.view.__class__.__module__
            parts = module.split(".")
            if len(parts) >= 2 and parts[0] == "apps":
                app_label = parts[1]
            else:
                app_label = parts[0]
        except (AttributeError, IndexError):
            return tags or []
        tag = APP_TAG_MAP.get(app_label, app_label.replace("_", " ").title())
        return [tag]

    def _get_default_tag(self):
        """Get the default tag that drf-spectacular would generate."""
        try:
            return self.view.__class__.__module__.split(".")[1].replace("_", " ").title()
        except (AttributeError, IndexError):
            return ""
