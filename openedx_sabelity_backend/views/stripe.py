# stripe_webhooks/views.py
import json
import stripe
import logging

from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from django.http import HttpResponse
from django.conf import settings

from openedx_sabelity_backend.stripe.handlers import WebhookEventRouter

webhook_router = WebhookEventRouter()
logger = logging.getLogger(__name__)

@csrf_exempt
@require_POST
def stripe_webhook_view(request):
    """
    Vista para procesar webhooks de Stripe.
    """
    payload = request.body
    sig_header = request.META.get('HTTP_STRIPE_SIGNATURE')

    if not sig_header:
        return HttpResponse("No signature header", status=400)

    try:
        # Verificar la firma del webhook
        secret_webhook_key = getattr(settings, 'STRIPE_WEBHOOK_SECRET',
                'whsec_592cb942d926edee3f461766651c125908eadb9908ee5df8b43f66b7057b76e0')
        event = stripe.Webhook.construct_event(
            payload, sig_header,
            secret_webhook_key
        )

        # Extraer datos del evento
        event_type = event['type']
        event_data = event['data']['object']

        # Registrar el evento recibido
        logger.info(f"Webhook recibido: {event_type}")

        # Enrutar el evento al manejador apropiado
        success = webhook_router.route_event(event_type, event_data)

        if success:
            return HttpResponse(status=200)
        else:
            # Devolvemos 200 para que Stripe no reintente, pero registramos el error
            logger.error(f"Error procesando el evento {event_type}")
            return HttpResponse(status=200)

    except stripe.error.SignatureVerificationError as e:
        # Firma inválida
        logger.error(f"Error de verificación de firma: {str(e)}")
        return HttpResponse("Invalid signature", status=400)
    except json.JSONDecodeError as e:
        # Payload inválido
        logger.error(f"Payload inválido: {str(e)}")
        return HttpResponse("Invalid payload", status=400)
    except Exception as e:
        # Error general
        logger.error(f"Error procesando webhook: {str(e)}")
        return HttpResponse("Error processing webhook", status=500)
