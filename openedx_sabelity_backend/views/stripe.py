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
    View to process Stripe webhooks.
    """
    payload = request.body

    sig_header = request.META.get('HTTP_STRIPE_SIGNATURE')

    if not sig_header:
        return HttpResponse("No signature header", status=400)

    try:
        secret_webhook_key = getattr(settings, 'STRIPE_WEBHOOK_SECRET',
                'whsec_592cb942d926edee3f461766651c125908eadb9908ee5df8b43f66b7057b76e0')
        event = stripe.Webhook.construct_event(
            payload, sig_header,
            secret_webhook_key
        )

        event_type = event['type']
        event_data = event['data']['object']

        logger.info(f"Webhook recibido: {event_type}")

        status = webhook_router.route_event(event_type, event_data)
        print("=====> ", status)
        if status == "success" or status == "no_handler_registered":
            return HttpResponse(status=200)
        else:
            logger.error(f"Error processing event {event_type}")
            return HttpResponse(status=500)

    except stripe.error.SignatureVerificationError as e:
        logger.error(f"Signature verification error: {str(e)}")
        return HttpResponse("Invalid signature", status=400)

    except json.JSONDecodeError as e:
        logger.error(f"Invalid payload: {str(e)}")
        return HttpResponse("Invalid payload", status=400)

    except Exception as e:
        logger.error(f"Error processing webhook: {str(e)}")
        return HttpResponse("Error processing webhook", status=500)
