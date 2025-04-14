"""
openedx_sabelity_backend Django application initialization.
"""

from django.apps import AppConfig
from edx_django_utils.plugins.constants import PluginURLs, PluginSettings


class OpenedxSabelityBackendConfig(AppConfig):
    """
    Configuration for the openedx_sabelity_backend Django application.
    """
    name = 'openedx_sabelity_backend'

    plugin_app = {
        PluginURLs.CONFIG: {
            'cms.djangoapp': {
                PluginURLs.NAMESPACE: 'course_deletion',
                PluginURLs.REGEX: r'^api/v1/',
                PluginURLs.RELATIVE_PATH: 'urls',
            }
        },

        PluginSettings.CONFIG: {
            'lms.djangoapp': {
                'common': {
                    PluginSettings.RELATIVE_PATH: 'settings.common',
                },
            },
            'cms.djangoapp': {
                'common': {
                    PluginSettings.RELATIVE_PATH: 'settings.common',
                },
            }
        }
    }

    def ready(self):
        from django.conf import settings
        if hasattr(settings, 'SERVICE_VARIANT') and settings.SERVICE_VARIANT == 'cms':
            import openedx_sabelity_backend.signals  # noqa
