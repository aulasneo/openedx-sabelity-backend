# management/commands/sync_stripe_products.py
from django.core.management.base import BaseCommand
import stripe
from django.conf import settings

from openedx_sabelity_backend.models import StripeProduct, StripePrice


class Command(BaseCommand):
    help = 'Sincroniza productos y precios desde Stripe'

    def handle(self, *args, **options):
        stripe.api_key = getattr(settings, 'STRIPE_SECRET_KEY', 'sk_test_51RBLmaPNzaCtIkjRdXYr7RxdE9vuJfyBhGugHKyO5MPeZrgQM9fQAb0qHhOrBmcmsS049kw0wgm2FLi86ocIY7Yb00iQnb10Sb')

        # Obtener productos de Stripe
        stripe_products = stripe.Product.list(active=True)

        for stripe_product in stripe_products.data:
            # Crear o actualizar producto en base de datos
            product, created = StripeProduct.objects.update_or_create(
                stripe_id=stripe_product.id,
                defaults={
                    'name': stripe_product.name,
                    'active': stripe_product.active,
                    'description': stripe_product.description,
                    'metadata': stripe_product.metadata,
                }
            )

            # Obtener y sincronizar precios para este producto
            stripe_prices = stripe.Price.list(product=stripe_product.id, active=True)

            for stripe_price in stripe_prices.data:
                # Determinar el tipo de ciclo (mensual/anual)
                if stripe_price.recurring:
                    interval = stripe_price.recurring.interval
                    interval_count = stripe_price.recurring.interval_count
                    if interval == 'month' and interval_count == 1:
                        billing_cycle = 'monthly'
                    elif interval == 'year' and interval_count == 1:
                        billing_cycle = 'annual'
                    else:
                        billing_cycle = f"{interval}_{interval_count}"
                else:
                    billing_cycle = 'one_time'

                # Crear o actualizar precio en base de datos
                StripePrice.objects.update_or_create(
                    stripe_id=stripe_price.id,
                    defaults={
                        'product': product,
                        'currency': stripe_price.currency,
                        'billing_cycle': billing_cycle,
                        'unit_amount': stripe_price.unit_amount,
                        'active': stripe_price.active,
                        'metadata': stripe_price.metadata,
                    }
                )

            self.stdout.write(
                self.style.SUCCESS(
                    f'Sincronizado producto {stripe_product.name}')
            )
