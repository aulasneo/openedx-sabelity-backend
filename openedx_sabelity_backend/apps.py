"""
openedx_sabelity_backend Django application initialization.
"""

from django.apps import AppConfig


class OpenedxSabelityBackendConfig(AppConfig):
    """
    Configuration for the openedx_sabelity_backend Django application.
    """

    name = 'openedx_sabelity_backend'
    
    plugin_app = {
        "settings_config": {
            "lms.djangoapp": {
                "common": {"relative_path": "settings.common"},
            },
        },
    }
