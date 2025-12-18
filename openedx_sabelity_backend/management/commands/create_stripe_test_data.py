"""
Management command para crear datos de prueba de Stripe en la base de datos
"""
from django.core.management.base import BaseCommand
from django.contrib.auth import get_user_model
from openedx_sabelity_backend.models import (
    Product,
    Plan,
    StripeCustomer,
    UserSubscription,
    CustomerCourse
)

User = get_user_model()


class Command(BaseCommand):
    help = 'Crea datos de prueba para el sistema de suscripciones de Stripe'

    def add_arguments(self, parser):
        parser.add_argument(
            '--username',
            type=str,
            default='Juan',
            help='Username del usuario para crear la suscripción (default: Juan)'
        )
        parser.add_argument(
            '--clear',
            action='store_true',
            help='Elimina todos los datos existentes antes de crear nuevos'
        )

    def handle(self, *args, **options):
        username = options['username']
        clear_data = options['clear']

        if clear_data:
            self.stdout.write(self.style.WARNING('Eliminando datos existentes...'))
            UserSubscription.objects.all().delete()
            CustomerCourse.objects.all().delete()
            StripeCustomer.objects.all().delete()
            Plan.objects.all().delete()
            Product.objects.all().delete()
            self.stdout.write(self.style.SUCCESS('✓ Datos eliminados'))

        # Crear productos
        self.stdout.write('\n📦 Creando productos...')
        
        product1, created = Product.objects.get_or_create(
            stripe_id='prod_test_1_course',
            defaults={
                'name': '1 Course',
                'active': True,
                'description': 'Perfect starting point for educators and small teams.',
                'courses_count': 1,
            }
        )
        self._log_creation('Producto', product1.name, created)

        product2, created = Product.objects.get_or_create(
            stripe_id='prod_test_3_courses',
            defaults={
                'name': '3 Courses',
                'active': True,
                'description': 'Ideal for growing course creators and small businesses.',
                'courses_count': 3,
            }
        )
        self._log_creation('Producto', product2.name, created)

        product3, created = Product.objects.get_or_create(
            stripe_id='prod_test_10_courses',
            defaults={
                'name': '10 Courses',
                'active': True,
                'description': 'Best for organizations with extensive course catalogs.',
                'courses_count': 10,
            }
        )
        self._log_creation('Producto', product3.name, created)

        # Crear planes (precios)
        self.stdout.write('\n💰 Creando planes de precios...')
        
        plan1, created = Plan.objects.get_or_create(
            stripe_id='price_test_1_course_month',
            defaults={
                'product': product1,
                'currency': 'usd',
                'billing_cycle': 'month',
                'unit_amount': 6900,  # $69.00
                'active': True,
            }
        )
        self._log_creation('Plan', f'{plan1.product.name} - ${plan1.unit_amount/100:.2f}/month', created)

        plan2, created = Plan.objects.get_or_create(
            stripe_id='price_test_3_courses_month',
            defaults={
                'product': product2,
                'currency': 'usd',
                'billing_cycle': 'month',
                'unit_amount': 12900,  # $129.00
                'active': True,
            }
        )
        self._log_creation('Plan', f'{plan2.product.name} - ${plan2.unit_amount/100:.2f}/month', created)

        plan3, created = Plan.objects.get_or_create(
            stripe_id='price_test_10_courses_month',
            defaults={
                'product': product3,
                'currency': 'usd',
                'billing_cycle': 'month',
                'unit_amount': 19900,  # $199.00
                'active': True,
            }
        )
        self._log_creation('Plan', f'{plan3.product.name} - ${plan3.unit_amount/100:.2f}/month', created)

        # Crear cliente Stripe para el usuario
        self.stdout.write(f'\n👤 Creando cliente Stripe para usuario "{username}"...')
        try:
            user = User.objects.get(username=username)
            customer, created = StripeCustomer.objects.get_or_create(
                user=user,
                defaults={'stripe_customer_id': f'cus_test_{username.lower()}'}
            )
            self._log_creation('Cliente Stripe', f'{user.username} ({customer.stripe_customer_id})', created)

            # Crear suscripción activa
            self.stdout.write('\n📋 Creando suscripción...')
            subscription, created = UserSubscription.objects.get_or_create(
                customer=customer,
                stripe_subscription_id=f'sub_test_{username.lower()}',
                defaults={
                    'plan': plan2,  # Plan de 3 cursos por defecto
                    'status': 'active',
                }
            )
            self._log_creation(
                'Suscripción',
                f'{user.username} - {subscription.plan.product.name} ({subscription.status})',
                created
            )

            # Resumen
            self.stdout.write('\n' + '='*60)
            self.stdout.write(self.style.SUCCESS('✅ Datos de prueba creados exitosamente'))
            self.stdout.write('='*60)
            self.stdout.write(f'\n📊 Resumen:')
            self.stdout.write(f'  • Productos: {Product.objects.count()}')
            self.stdout.write(f'  • Planes: {Plan.objects.count()}')
            self.stdout.write(f'  • Clientes: {StripeCustomer.objects.count()}')
            self.stdout.write(f'  • Suscripciones: {UserSubscription.objects.count()}')
            self.stdout.write(f'\n👤 Usuario: {user.username}')
            self.stdout.write(f'  • Plan actual: {subscription.plan.product.name}')
            self.stdout.write(f'  • Cursos disponibles: {subscription.plan.product.courses_count}')
            self.stdout.write(f'  • Estado: {subscription.status}')
            self.stdout.write('\n' + '='*60)

        except User.DoesNotExist:
            self.stdout.write(
                self.style.ERROR(f'\n❌ Error: Usuario "{username}" no encontrado.')
            )
            self.stdout.write(
                self.style.WARNING(f'\nCrea el usuario primero o usa --username con un usuario existente')
            )
            self.stdout.write(f'\nUsuarios disponibles:')
            for u in User.objects.all()[:5]:
                self.stdout.write(f'  • {u.username}')

    def _log_creation(self, item_type, name, created):
        """Helper para mostrar si un item fue creado o ya existía"""
        if created:
            self.stdout.write(self.style.SUCCESS(f'  ✓ {item_type} creado: {name}'))
        else:
            self.stdout.write(self.style.WARNING(f'  ⚠ {item_type} ya existe: {name}'))
