from rest_framework import serializers
from openedx_sabelity_backend.models import Product


class ProductSerializer(serializers.ModelSerializer):

    class Meta:
        model = Product
        fields = "__all__"

    def to_representation(self, instance):
        data = super(ProductSerializer, self).to_representation(instance)
        product_price = instance.prices.all().last()
        if product_price:
            # Campos derivados del último precio activo asociado al producto
            data['currency'] = product_price.currency
            data['billing_cycle'] = product_price.billing_cycle
            data['amount'] = product_price.get_amount_display()
            # Exponer explícitamente el ID de precio de Stripe para usarlo como price_id en el frontend
            data['price_id'] = product_price.stripe_id
        return data
