#!/usr/bin/env python
"""
Test completo para CourseCreator con debugging detallado
Ejecutar: python manage.py cms shell < test_course_creator.py
"""

import logging
import traceback

print("🧪 TEST COMPLETO COURSECREATOR")
print("=" * 60)

# Imports
from django.contrib.auth import get_user_model
from common.djangoapps.student.auth import is_content_creator, user_has_role
from common.djangoapps.student.roles import CourseCreatorRole, GlobalStaff
from openedx_sabelity_backend.utils import update_course_creator_status
from cms.djangoapps.course_creators.models import CourseCreator
from organizations.models import Organization
from openedx_sabelity_backend.models import StripeCustomer

User = get_user_model()

# Configuración
username = "gabrielC1409"
username_upper = username.upper()

# Configurar logging
logging.basicConfig(level=logging.INFO, format='%(levelname)s: %(message)s')
logger = logging.getLogger('openedx_sabelity_backend.utils')

try:
    user = User.objects.get(username=username)
    print(f"👤 Usuario: {user.email}")
except User.DoesNotExist:
    print(f"❌ Usuario {username} no existe")
    exit()

# ========== SECCIÓN 1: ESTADO INICIAL ==========
print(f"\n📋 ESTADO INICIAL DETALLADO:")
print(f"   is_staff: {user.is_staff}")
print(f"   is_active: {user.is_active}")
print(f"   GlobalStaff: {user_has_role(user, GlobalStaff())}")

role_before = user_has_role(user, CourseCreatorRole())
print(f"   CourseCreatorRole: {role_before}")

can_create_before = is_content_creator(user, username_upper)
print(f"   is_content_creator '{username_upper}': {can_create_before}")
can_create_other_before = is_content_creator(user, "OTRA_ORG")
print(f"   is_content_creator 'OTRA_ORG': {can_create_other_before}")

# ========== SECCIÓN 2: DEBUG FUNCTION STATE ==========
print(f"\n🔍 DEBUG ESTADO DE LA FUNCIÓN:")
try:
    cc = CourseCreator.objects.get(user=user)
    print(f"   CourseCreator state: {cc.state}")
    print(f"   all_organizations: {cc.all_organizations}")
    print(f"   organizations.count(): {cc.organizations.count()}")
    for org in cc.organizations.all():
        print(f"     - {org.short_name}")
except CourseCreator.DoesNotExist:
    print("   CourseCreator no existe")

stripe_customer = StripeCustomer.objects.filter(user=user).first()
stripe_ready = stripe_customer is not None and bool(getattr(stripe_customer, "stripe_customer_id", None))
print(f"   Stripe ready: {stripe_ready}")

org_for_user = Organization.objects.filter(short_name__iexact=username).first()
print(f"   Organization: {org_for_user.short_name if org_for_user else 'None'}")

# ========== SECCIÓN 3: EJECUTAR FUNCIÓN CON DEBUG ==========
print(f"\n🔧 EJECUTANDO update_course_creator_status CON DEBUG...")

# Remover role para test limpio
course_creator_role = CourseCreatorRole()
if user_has_role(user, course_creator_role):
    course_creator_role.remove_users(user)
    print("   🔄 CourseCreatorRole removido para test limpio")

try:
    resultado = update_course_creator_status(user, 'granted')
    print(f"   ✅ Resultado: {resultado}")
except Exception as e:
    print(f"   ❌ Excepción: {type(e).__name__}: {str(e)}")
    traceback.print_exc()
    exit()

# ========== SECCIÓN 4: VERIFICAR RESULTADO ==========
print(f"\n✅ ESTADO DESPUÉS DE LA FUNCIÓN:")
role_after = user_has_role(user, CourseCreatorRole())
print(f"   CourseCreatorRole: {role_after}")
can_create_after = is_content_creator(user, username_upper)
print(f"   is_content_creator '{username_upper}': {can_create_after}")
can_create_other_after = is_content_creator(user, "OTRA_ORG")
print(f"   is_content_creator 'OTRA_ORG': {can_create_other_after}")

# ========== SECCIÓN 5: AUTO-REPARACIÓN SI ES NECESARIO ==========
if not role_after:
    print(f"\n🔧 AUTO-REPARACIÓN: Asignando CourseCreatorRole manualmente...")
    try:
        CourseCreatorRole().add_users(user)
        role_final = user_has_role(user, CourseCreatorRole())
        can_create_final = is_content_creator(user, username_upper)
        can_create_other_final = is_content_creator(user, "OTRA_ORG")
        print(f"   ✅ CourseCreatorRole ahora: {role_final}")
        print(f"   ✅ is_content_creator '{username_upper}': {can_create_final}")
        print(f"   ✅ is_content_creator 'OTRA_ORG': {can_create_other_final}")
        
        # Actualizar variables para el resumen final
        role_after = role_final
        can_create_after = can_create_final
        can_create_other_after = can_create_other_final
    except Exception as e:
        print(f"   ❌ Error en auto-reparación: {str(e)}")

# ========== SECCIÓN 6: INVESTIGACIÓN DE BYPASS ==========
print(f"\n🔍 INVESTIGANDO BYPASS DE ORGANIZACIONES:")

# Remover role temporalmente para comparar
CourseCreatorRole().remove_users(user)
print("   🔄 Role removido para test comparativo")

# Test sin role
can_create_own_no_role = is_content_creator(user, username_upper)
can_create_other_no_role = is_content_creator(user, "OTRA_ORG")
print(f"   Sin Role - {username_upper}: {can_create_own_no_role}")
print(f"   Sin Role - OTRA_ORG: {can_create_other_no_role}")

# Restaurar role
CourseCreatorRole().add_users(user)
print("   🔄 Role restaurado")

# Test con role
can_create_own_with_role = is_content_creator(user, username_upper)
can_create_other_with_role = is_content_creator(user, "OTRA_ORG")
print(f"   Con Role - {username_upper}: {can_create_own_with_role}")
print(f"   Con Role - OTRA_ORG: {can_create_other_with_role}")

# Análisis del comportamiento
print(f"\n   📊 ANÁLISIS:")
if can_create_own_with_role and can_create_other_with_role:
    print("   ⚠️  CourseCreatorRole ES GLOBAL - bypassa restricciones")
    print("   🔧 Necesidad: Encontrar alternativa para restricciones por org")
else:
    print("   ✅ CourseCreatorRole respeta restricciones")

# Actualizar variables para resumen final
role_after = user_has_role(user, CourseCreatorRole())
can_create_after = can_create_own_with_role
can_create_other_after = can_create_other_with_role

# ========== SECCIÓN 7: RESUMEN FINAL ==========
print(f"\n🎯 RESUMEN FINAL:")
if can_create_after and not can_create_other_after:
    print("   🎉 PERFECTO: Usuario puede crear en su org, pero no en otras")
    print(f"   📝 Organización para crear cursos: '{username_upper}'")
    print("   ✅ Configuración correcta para producción")
elif role_after and can_create_after and can_create_other_after:
    print("   ⚠️  PROBLEMA IDENTIFICADO: CourseCreatorRole es GLOBAL")
    print("   📋 Situación: Usuario puede crear cursos en CUALQUIER organización")
    print("   🔧 Solución necesaria: Usar permisos específicos por organización")
    print("   📝 Alternativas: InstructorRole por organización específica")
elif not role_after:
    print("   ❌ FALTA: CourseCreatorRole no asignado")
    print("   🔧 La función update_course_creator_status tiene un bug")
else:
    print("   ❌ PROBLEMA DESCONOCIDO: Revisar configuración manual")

print("\n🎯 RECOMENDACIÓN PARA PRODUCCIÓN:")
if can_create_after and can_create_other_after:
    print("   ⚠️  CourseCreatorRole NO es apropiado para restricciones por org")
    print("   🔧 Considerar usar InstructorRole o CourseStaffRole por organización")
    print("   📚 Investigar: roles específicos en lugar de CourseCreatorRole global")

print("=" * 60)
print("FIN DEL TEST COMPLETO")
print("=" * 60)