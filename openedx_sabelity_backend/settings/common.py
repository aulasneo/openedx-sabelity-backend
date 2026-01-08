# coding=utf-8
"""
Common Pluggable Django App settings.
"""
def plugin_settings(settings):
    """
    Inject local settings into django settings.
    """
    # Configuración CORS para permitir peticiones desde Sabelity MFE
    sabelity_origins = [
        "http://apps.local.openedx.io:2300",
        "http://localhost:2300",
    ]
    
    # Agregar orígenes a CORS_ORIGIN_WHITELIST
    if hasattr(settings, 'CORS_ORIGIN_WHITELIST'):
        if isinstance(settings.CORS_ORIGIN_WHITELIST, list):
            settings.CORS_ORIGIN_WHITELIST.extend(sabelity_origins)
        else:
            # Si es un tuple o set, convertir a lista
            settings.CORS_ORIGIN_WHITELIST = list(settings.CORS_ORIGIN_WHITELIST) + sabelity_origins
    
    # Agregar orígenes a CSRF_TRUSTED_ORIGINS
    if hasattr(settings, 'CSRF_TRUSTED_ORIGINS'):
        if isinstance(settings.CSRF_TRUSTED_ORIGINS, list):
            settings.CSRF_TRUSTED_ORIGINS.extend(sabelity_origins)
        else:
            settings.CSRF_TRUSTED_ORIGINS = list(settings.CSRF_TRUSTED_ORIGINS) + sabelity_origins
    
    # Habilitar credenciales CORS
    settings.CORS_ALLOW_CREDENTIALS = True
    
    # Configuración para CourseCreator y creación de cursos
    if not hasattr(settings, 'FEATURES'):
        settings.FEATURES = {}
    
    settings.FEATURES.update({
        'ENABLE_CREATOR_GROUP': True,    # Activa el sistema de CourseCreator por organización
        'DISABLE_COURSE_CREATION': False, # Permite la creación de cursos
    })

