"""RBAC constants — role hierarchy and permission matrix."""

ROLE_HIERARCHY = {
    "consumer": 10,
    "brand_staff": 20,
    "brand_admin": 30,
    "brand_owner": 40,
    "platform_admin": 100,
}

VALID_ROLE_NAMES = set(ROLE_HIERARCHY.keys())

PERMISSION_MATRIX = {
    "consumer": [
        "intent.add_intent",
        "intent.view_intent",
        "offer.view_offer",
        "catalog.view_product",
    ],
    "brand_staff": [
        "offer.view_offer",
        "offer.add_offer",
        "catalog.view_product",
        "catalog.change_product",
        "analytics.view_analytics",
    ],
    "brand_admin": [
        # Inherits brand_staff +
        "offer.view_offer",
        "offer.add_offer",
        "catalog.view_product",
        "catalog.change_product",
        "analytics.view_analytics",
        "offer.manage_automation",
        "identity.manage_brand_staff",
        "transaction.process_refund",
    ],
    "brand_owner": [
        # Inherits brand_admin +
        "offer.view_offer",
        "offer.add_offer",
        "catalog.view_product",
        "catalog.change_product",
        "analytics.view_analytics",
        "offer.manage_automation",
        "identity.manage_brand_staff",
        "transaction.process_refund",
        "identity.manage_brand_settings",
        "identity.manage_brand_billing",
    ],
    "platform_admin": [
        "intent.add_intent",
        "intent.view_intent",
        "offer.view_offer",
        "offer.add_offer",
        "catalog.view_product",
        "catalog.change_product",
        "analytics.view_analytics",
        "offer.manage_automation",
        "identity.manage_brand_staff",
        "transaction.process_refund",
        "identity.manage_brand_settings",
        "identity.manage_brand_billing",
        "identity.manage_users",
        "identity.manage_brands",
        "analytics.view_all_data",
    ],
}
