from datetime import datetime

from django.shortcuts import redirect, render
from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated, AllowAny
from rest_framework.response import Response
from django.contrib import messages

from openedx_sabelity_backend import errors
from openedx_sabelity_backend.base_interfaces import logger
from openedx_sabelity_backend.models import StripeProduct, UserSubscription
from openedx_sabelity_backend.serializers.products import ProductSerializer
from openedx_sabelity_backend.stripe.services.checkout import CheckoutSessionService

# TODO: Quitar el permiso metodo y datos hard codeados

class SubscriptionViewSet(viewsets.ViewSet):
    """
    ViewSet for managing subscriptions and purchase processes
    """
    permission_classes = [AllowAny]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.checkout_service = CheckoutSessionService()

    @action(detail=False, methods=['get'])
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
        plan_type = request.data.get('plan_type', 'prod_S5rLn3ISHCMmB1')
        billing_cycle = request.data.get('billing_cycle', 'monthly')

        if not plan_type:
            return Response(
                {'error': 'plan_type is required'},
                status=status.HTTP_400_BAD_REQUEST
            )

        # Success and cancellation URLs
        base_url = request.build_absolute_uri('/').rstrip('/')
        success_url = f"{base_url}/api/v1/course-subscription/success?session_id={{CHECKOUT_SESSION_ID}}"
        cancel_url = f"{base_url}/"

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

    @action(detail=False, methods=['get'], permission_classes=[IsAuthenticated])
    def success(self, request):
        """
        Vista que maneja la redirección después de un pago exitoso de Stripe.

        Esta vista:
        1. Recupera el session_id de la URL
        2. Verifica el estado de la transacción con Stripe
        3. Comprueba si el webhook ya ha activado la suscripción
        4. Renderiza el template con la información relevante
        """
        session_id = request.GET.get('session_id')

        if not session_id:
            messages.error(request, "Solicitud inválida - falta información de la sesión.")
            return redirect('subscription_plans')

        try:
            # Usar el servicio de checkout para recuperar la sesión
            session = self.checkout_service.retrieve_session(session_id)

            # Obtener información de la suscripción
            subscription_id = session.get('subscription')

            # Verificar si la suscripción ya existe en nuestra base de datos (creada por webhook)
            subscription_activated = False
            if subscription_id:
                subscription_activated = UserSubscription.objects.filter(
                    user=request.user,
                    stripe_subscription_id=subscription_id,
                    status="active"
                ).exists()

            # Obtener información del plan desde los metadatos
            metadata = session.get('metadata', {})
            plan_type = metadata.get('plan_type', '')
            courses_count = metadata.get('courses_count', '0')

            # Intentar obtener más información del plan desde la base de datos
            plan_name = "Plan de suscripción"
            try:
                if plan_type:
                    product = StripeProduct.objects.get(stripe_id=plan_type)
                    plan_name = product.name
            except StripeProduct.DoesNotExist:
                logger.warning(f"No se encontró el producto con ID {plan_type}")

            # Contexto para la plantilla
            context = {
                'session_id': session_id,
                'subscription_id': subscription_id,
                'plan_type': plan_type,
                'plan_name': plan_name,
                'courses_count': courses_count,
                'subscription_activated': subscription_activated,
                'payment_status': session.get('payment_status'),
                'customer_email': session.get('customer_details', {}).get('email', request.user.email),
                'timestamp': datetime.now(),
            }

            return render(request, 'openedx_sabelity_backend/success_subscription.html', context)

        except Exception as e:
            logger.error(f"Error al procesar la página de éxito para la sesión {session_id}: {str(e)}")
            messages.error(request,
                           "Ocurrió un error al verificar tu pago. Si tu pago fue exitoso, tu suscripción se activará pronto.")
            return redirect('subscription_plans')

    @action(detail=False, methods=['get'], permission_classes=[IsAuthenticated])
    def cancel(self, request):
        """
         Vista que maneja la redirección cuando un usuario cancela el proceso de pago en Stripe.

         Esta vista:
         1. Recibe al usuario después de cancelar el checkout de Stripe
         2. Muestra información sobre la cancelación y opciones para continuar
         3. Opcionalmente recopila información sobre la razón de la cancelación
         """
        try:
            # Intentar recuperar información del plan que el usuario estaba considerando
            # Nota: Esto puede no estar disponible ya que el proceso se canceló
            plan_type = request.session.get('last_plan_type', '')
            plan_name = "Plan de suscripción"

            if plan_type:
                try:
                    product = StripeProduct.objects.get(stripe_id=plan_type)
                    plan_name = product.name
                except StripeProduct.DoesNotExist:
                    logger.info(f"No se encontró producto para plan_type={plan_type}")

            # Contexto para la plantilla
            context = {
                'plan_type': plan_type,
                'plan_name': plan_name,
                'customer_email': request.user.email,
                'timestamp': datetime.now(),
            }

            return render(request, 'openedx_sabelity_backend/cancel_subscription.html', context)

        except Exception as e:
            logger.error(f"Error al procesar página de cancelación: {str(e)}")
            # Aún con error, mostramos la página de cancelación con información mínima
            return render(request, 'openedx_sabelity_backend/cancel_subscription.html', {
                'timestamp': datetime.now(),
            })
