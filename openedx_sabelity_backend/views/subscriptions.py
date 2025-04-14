from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated, AllowAny
from rest_framework.response import Response

from openedx_sabelity_backend import errors
from openedx_sabelity_backend.base_interfaces import logger
from openedx_sabelity_backend.models import StripeProduct
from openedx_sabelity_backend.serializers.products import ProductSerializer
from openedx_sabelity_backend.stripe.services.checkout import CheckoutSessionService

# TODO: Quitar el permiso metodo y datos hard codeados

class SubscriptionViewSet(viewsets.ViewSet):
    """
    ViewSet for managing subscriptions and purchase processes
    """
    permission_classes = [IsAuthenticated]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.checkout_service = CheckoutSessionService()

    @action(detail=False, methods=['post'])
    def create_checkout(self, request):
        """
        Creates a checkout session for a subscription

        Request Body:
        {
            "plan_type": "prod_S5rLn3ISHCMmB1",
            "billing_cycle": "monthly" // optional, default: "monthly"
        }

        Returns:
            Response with checkout session details or error
        """
        plan_type = request.data.get('plan_type')
        billing_cycle = request.data.get('billing_cycle', 'monthly')

        if not plan_type:
            return Response(
                {'error': 'plan_type is required'},
                status=status.HTTP_400_BAD_REQUEST
            )

        # Success and cancellation URLs
        base_url = request.build_absolute_uri('/').rstrip('/')
        success_url = f"{base_url}/subscriptions/success?session_id={{CHECKOUT_SESSION_ID}}"
        cancel_url = f"{base_url}/subscriptions/cancel"

        # Create the checkout session
        try:
            result = self.checkout_service.create_checkout_for_plan(
                user=request.user,
                plan_type=plan_type,
                success_url=success_url,
                cancel_url=cancel_url,
                billing_cycle=billing_cycle
            )

            return Response(result)
        except Exception as e:
            return Response(
                {'error': str(e)},
                status=status.HTTP_400_BAD_REQUEST
            )

    @action(detail=False, methods=['get'])
    def list_products(self, request, *args, **kwargs):
        try:
            products = StripeProduct.objects.all().order_by('-name')
            data = ProductSerializer(products, many=True).data

            if not data:
                raise errors.DataSourceEmpty('Empty data for request parameters')

            response_status = status.HTTP_200_OK

        except errors.DataSourceEmpty as ex1:
            logger.error(f"{str(ex1)}")
            data = {'content': []}
            response_status = status.HTTP_204_NO_CONTENT

        except Exception as ex:
            logger.error(f"Unexpected error fetching list products: {ex}")
            raise

        return Response(data, response_status)

