from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from openedx_sabelity_backend.stripe.services.checkout import CheckoutSessionService


class SubscriptionViewSet(viewsets.ViewSet):
    """
    ViewSet para gestionar suscripciones y procesos de compra
    """
    permission_classes = [IsAuthenticated]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.checkout_service = CheckoutSessionService()

    @action(detail=False, methods=['post'])
    def create_checkout(self, request):
        """
        Crea una sesión de checkout para una suscripción

        Body:
        {
            "plan_type": "plan_3cursos",
            "billing_cycle": "monthly" // opcional, default: "monthly"
        }
        """
        plan_type = request.data.get('plan_type')
        billing_cycle = request.data.get('billing_cycle', 'monthly')

        if not plan_type:
            return Response(
                {'error': 'plan_type is required'},
                status=status.HTTP_400_BAD_REQUEST
            )

        # URLs de éxito y cancelación
        base_url = request.build_absolute_uri('/').rstrip('/')
        success_url = f"{base_url}/subscriptions/success?session_id={{CHECKOUT_SESSION_ID}}"
        cancel_url = f"{base_url}/subscriptions/cancel"

        # Crear la sesión de checkout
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



