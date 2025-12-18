from django.core.management.base import BaseCommand
from django.contrib.auth import get_user_model
from openedx_sabelity_backend.models import Product, Plan, StripeCustomer, UserSubscription

User = get_user_model()


class Command(BaseCommand):
    help = 'Crea datos de prueba para suscripciones'

    def handle(self, *args, **options):
        # Crear productos de prueba
        product1, _ = Product.objects.get_or_create(
            stripe_id='prod_test_1_course',
            defaults={
                'name': '1 Course',
                'active': True,
                'description': 'Perfect starting point for educators and small teams.',
                'courses_count': 1,
            }
        )
        self.stdout.write(self.style.SUCCESS(f'Producto creado: {product1.name}'))

        product2, _ = Product.objects.get_or_create(
            stripe_id='prod_test_3_courses',
            defaults={
                'name': '3 Courses',
                'active': True,
                'description': 'Ideal for growing course creators and small businesses.',
                'courses_count': 3,
            }
        )
        self.stdout.write(self.style.SUCCESS(f'Producto creado: {product2.name}'))

        product3, _ = Product.objects.get_or_create(
            stripe_id='prod_test_10_courses',
            defaults={
                'name': '10 Courses',
                'active': True,
                'description': 'Best for organizations with extensive course catalogs.',
                'courses_count': 10,
            }
        )
        self.stdout.write(self.style.SUCCESS(f'Producto creado: {product3.name}'))

        # Crear planes (precios)
        plan1, _ = Plan.objects.get_or_create(
            stripe_id='price_test_1_course_month',
            defaults={
                'product': product1,
                'currency': 'usd',
                'billing_cycle': 'month',
                'unit_amount': 6900,  # $69.00
                'active': True,
            }
        )
        self.stdout.write(self.style.SUCCESS(f'Plan creado: {plan1}'))

        plan2, _ = Plan.objects.get_or_create(
            stripe_id='price_test_3_courses_month',
            defaults={
                'product': product2,
                'currency': 'usd',
                'billing_cycle': 'month',
                'unit_amount': 12900,  # $129.00
                'active': True,
            }
        )
        self.stdout.write(self.style.SUCCESS(f'Plan creado: {plan2}'))

        plan3, _ = Plan.objects.get_or_create(
            stripe_id='price_test_10_courses_month',
            defaults={
                'product': product3,
                'currency': 'usd',
                'billing_cycle': 'month',
                'unit_amount': 19900,  # $199.00
                'active': True,
            }
        )
        self.stdout.write(self.style.SUCCESS(f'Plan creado: {plan3}'))

        # Crear StripeCustomer para el usuario actual si existe
        try:
            user = User.objects.get(username='Juan')
            customer, created = StripeCustomer.objects.get_or_create(
                user=user,
                defaults={'stripe_customer_id': 'cus_test_juan'}
            )
            if created:
                self.stdout.write(self.style.SUCCESS(f'Cliente Stripe creado para: {user.username}'))
            else:
                self.stdout.write(self.style.WARNING(f'Cliente Stripe ya existe para: {user.username}'))

            # Crear suscripción de prueba
            subscription, created = UserSubscription.objects.get_or_create(
                customer=customer,
                stripe_subscription_id='sub_test_juan',
                defaults={
                    'plan': plan2,  # Plan de 3 cursos
                    'status': 'active',
                }
            )
            if created:
                self.stdout.write(self.style.SUCCESS(f'Suscripción creada para: {user.username} - Plan: {plan2.product.name}'))
            else:
                self.stdout.write(self.style.WARNING(f'Suscripción ya existe para: {user.username}'))

        except User.DoesNotExist:
            self.stdout.write(self.style.WARNING('Usuario "Juan" no encontrado. Crea el usuario primero.'))

        self.stdout.write(self.style.SUCCESS('\n✅ Datos de prueba creados exitosamente'))
