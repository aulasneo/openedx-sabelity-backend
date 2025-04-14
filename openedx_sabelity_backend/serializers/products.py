from rest_framework import serializers
from openedx_sabelity_backend.models import StripeProduct


class ProductSerializer(serializers.ModelSerializer):

    class Meta:
        model = StripeProduct
        fields = "__all__"

    def to_representation(self, instance):
        data = super(ProductSerializer, self).to_representation(instance)
        product_price = instance.prices.all().last()
        data['currency'] = product_price.currency
        data['billing_cycle'] = product_price.billing_cycle
        data['amount'] = product_price.get_amount_display()
        return data
