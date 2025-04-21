from datetime import datetime

import stripe
import logging
from typing import Dict, Any, List

from django.contrib.auth import get_user_model

from openedx_sabelity_backend.base_interfaces import WebhookEventHandler
from openedx_sabelity_backend.models import PaymentRecord, UserSubscription, StripeCustomer, StripePrice
from openedx_sabelity_backend.stripe.services.customer import CustomerService
from openedx_sabelity_backend.utils import CourseInventoryFactory, extract_subscription_id

logger = logging.getLogger(__name__)

User = get_user_model()

# TODO: Implement an email sender post subscription creation
class SubscriptionCreatedHandler(WebhookEventHandler):
    """
    Handler for 'customer.subscription.created' webhook events.

    This handler processes new Stripe subscription events by:
    1. Extracting customer and user information from the event
    2. Mapping subscription price to available courses
    3. Creating a database record for the new subscription
    4. Logging the process for tracking and debugging
    """

    @property
    def event_types(self) -> List[str]:
        return ["customer.subscription.created"]

    def handle(self, subscription: Dict[str, Any]) -> bool:
        """
        Process a new subscription creation event.

        Args:
            subscription (Dict[str, Any]): Stripe webhook event data containing
                subscription details

        Returns:
            bool: True if the subscription was successfully processed,
                  False otherwise

        Detailed workflow:
        - Extracts customer and subscription information
        - Validates required metadata
        - Maps subscription price to course count
        - Creates a UserSubscription database record
        - Handles potential errors with comprehensive logging
        """
        try:
            # Get customer metadata to identify the user
            customer_id = subscription.get("customer")
            if not customer_id:
                logger.error("No customer_id found in the subscription")
                return False

            strip_user = StripeCustomer.objects.get(stripe_customer_id=customer_id)
            user = strip_user.user
            user_id = user.id

            if not user_id:
                logger.error(f"No user_id found in customer metadata for {customer_id}")
                return False

            # Get subscription items
            items = subscription.get("items", {}).get("data", [])
            if not items:
                logger.error(f"No items found in subscription {subscription.get('id')}")
                return False

            # Extract price information
            price_id = items[0].get("price", {}).get("id")
            price_instance = StripePrice.objects.get(stripe_id=price_id)
            courses_count = price_instance.product.courses_count

            UserSubscription.objects.create(
                user=user,
                stripe_subscription_id=subscription.get("id"),
                stripe_customer_id=customer_id,
                stripe_price_id=price_id,
                courses_count=courses_count,
                status=subscription.get("status")
            )

            logger.info(f"Subscription {subscription.get('id')} processed successfully for user {user_id}")
            return True

        except Exception as e:
            logger.error(f"Error processing subscription.created: {str(e)}")
            return False


class SubscriptionUpdatedHandler(WebhookEventHandler):
    """
    Handler for 'customer.subscription.updated' webhook events.

    This handler manages updates to existing Stripe subscriptions by:
    1. Retrieving the specific subscription
    2. Updating the subscription status in the local database
    3. Handling changes in subscription plan and course count
    4. Logging the update process for tracking
    """

    @property
    def event_types(self) -> List[str]:
        return ["customer.subscription.updated"]

    def handle(self, subscription: Dict[str, Any]) -> bool:
        """
        Process a subscription update event.

        Args:
            subscription (Dict[str, Any]): Stripe webhook event data containing
                updated subscription details

        Returns:
            bool: True if the subscription was successfully updated,
                  False otherwise
        """

        try:
            subscription_id = subscription.get("id")
            status = subscription.get("status")

            user_subscription = UserSubscription.objects.filter(
                stripe_subscription_id=subscription_id
            ).first()

            if not user_subscription:
                logger.error(f"Subscription {subscription_id} not found in database")
                return False

            # Save the previous course count before updating
            old_courses_count = user_subscription.courses_count
            old_status = user_subscription.status

            # Update status
            user_subscription.status = status

            # Check if there's a plan change
            items = subscription.get('items', {}).get('data', [])
            if items:
                new_price_id = items[0].get('price', {}).get('id')

                if new_price_id != user_subscription.stripe_price_id:
                    # Map to new course count
                    price_to_courses = {
                        "price_1curso": 1,
                        "price_3cursos": 3,
                        "price_10cursos": 10,
                    }

                    new_courses_count = price_to_courses.get(new_price_id, 0)
                    user_subscription.stripe_price_id = new_price_id
                    user_subscription.courses_count = new_courses_count

                    # Manage course inventory changes
                    inventory_service = CourseInventoryFactory()
                    success, message = inventory_service.manage_courses_on_subscription_change(
                        str(user_subscription.id),
                        old_courses_count,
                        new_courses_count
                    )

                    if not success:
                        logger.warning(
                            f"Issue managing course inventory for updated subscription {subscription_id}: {message}")
                    else:
                        logger.info(f"Course inventory updated: {old_courses_count} -> {new_courses_count}. {message}")

            # Save changes
            user_subscription.save()

            logger.info(f"Subscription {subscription_id} updated: {old_status} -> {status}")
            return True

        except Exception as e:
            logger.error(f"Error processing subscription.updated: {str(e)}")
            return False


class SubscriptionDeletedHandler(WebhookEventHandler):
    """
    Handler for 'customer.subscription.deleted' webhook events.

    This handler manages the cancellation of Stripe subscriptions by:
    1. Identifying the specific subscription
    2. Marking the subscription as canceled in the local database
    3. Managing the course inventory changes
    4. Recording the cancellation timestamp
    5. Logging the cancellation process
    """

    @property
    def event_types(self) -> List[str]:
        return ["customer.subscription.deleted"]

    def handle(self, subscription: Dict[str, Any]) -> bool:
        """
        Process a subscription deletion event.

        Args:
            subscription (Dict[str, Any]): Stripe webhook event data containing
                deleted subscription details

        Returns:
            bool: True if the subscription was successfully marked as canceled,
                  False otherwise
        """
        try:
            subscription_id = subscription.get("id")

            # Mark subscription as canceled in database
            user_subscription = UserSubscription.objects.filter(
                stripe_subscription_id=subscription_id
            ).first()

            if not user_subscription:
                logger.error(f"Subscription {subscription_id} not found in database")
                return False

            # Save current course count before updating
            old_courses_count = user_subscription.courses_count

            # Update status and save cancellation date
            user_subscription.status = "canceled"
            user_subscription.canceled_at = subscription.get("canceled_at")
            user_subscription.save()

            # Manage course inventory for canceled subscription
            inventory_service = CourseInventoryFactory()
            success, message = inventory_service.manage_courses_on_subscription_change(
                str(user_subscription.id),
                old_courses_count,
                0  # New course count is zero since subscription is canceled
            )

            if not success:
                logger.warning(
                    f"Issue managing course inventory for canceled subscription {subscription_id}: {message}")
            else:
                logger.info(f"Course inventory updated for canceled subscription. {message}")

            logger.info(f"Subscription {subscription_id} marked as canceled")
            return True

        except Exception as e:
            logger.error(f"Error processing subscription.deleted: {str(e)}")
            return False


class PaymentSucceededHandler(WebhookEventHandler):
    """
    Handler for 'invoice.payment_succeeded' webhook events.

    This handler manages successful payment events by:
    1. Verifying the payment is for a subscription
    2. Finding the corresponding local subscription with retry mechanism
    3. Creating a payment record in the database
    4. Logging the payment process
    """

    # Número máximo de reintentos
    MAX_RETRIES = 10
    # Tiempo entre reintentos (en segundos)
    RETRY_DELAY = 5

    @property
    def event_types(self) -> List[str]:
        return ["invoice.payment_succeeded"]

    def handle(self, invoice: Dict[str, Any]) -> bool:
        """
        Process a successful payment event with retry mechanism.
        """
        try:
            # Check if invoice is for a subscription
            subscription_id = extract_subscription_id(invoice)
            if not subscription_id:
                # Not a subscription invoice
                return True

            user_subscription = None
            retries = 0

            while retries < self.MAX_RETRIES:
                user_subscription = UserSubscription.objects.filter(
                    stripe_subscription_id=subscription_id
                ).last()

                if user_subscription:
                    break

                # Esperar antes de reintentar
                import time
                time.sleep(self.RETRY_DELAY)
                retries += 1
                logger.info(f"Retry {retries}/{self.MAX_RETRIES} finding subscription {subscription_id}")

            if not user_subscription:
                logger.error(f"Subscription {subscription_id} not found in database after {self.MAX_RETRIES} retries")
                # Opcionalmente, guardar el evento para procesarlo más tarde
                self._save_for_later_processing(invoice, subscription_id)
                return False

            timestamp = invoice.get("created")  # o invoice.get("effective_at"), etc.
            payment_date = datetime.fromtimestamp(timestamp)

            # Record the payment
            PaymentRecord.objects.create(
                user_subscription=user_subscription,
                invoice_id=invoice.get("id"),
                amount_paid=invoice.get("amount_paid"),
                status="paid",
                payment_date=payment_date
            )

            logger.info(f"Payment recorded for subscription {subscription_id}")
            return True

        except Exception as e:
            logger.error(f"Error processing invoice.payment_succeeded: {str(e)}")
            return False

    def _save_for_later_processing(self, invoice: Dict[str, Any], subscription_id: str):
        """
        Opcional: Guardar el evento para procesarlo más tarde con una tarea programada
        """
        # Implementar lógica para guardar en una tabla de eventos pendientes
        # Ejemplo:
        # PendingPaymentEvent.objects.create(
        #     subscription_id=subscription_id,
        #     invoice_id=invoice.get("id"),
        #     invoice_data=invoice,
        #     retries=0
        # )
        logger.warning(f"Payment for subscription {subscription_id} saved for later processing")

class WebhookEventRouter:
    """
    Webhook event router that directs incoming Stripe webhook events
    to the appropriate event handlers.

    Key responsibilities:
    1. Register all available webhook event handlers
    2. Route incoming events to their specific handlers
    3. Manage multiple handlers for the same event type
    4. Provide comprehensive error handling and logging
    """

    def __init__(self):
        """
        Initialize the webhook event router.

        Sets up a dictionary to map event types to their corresponding handlers.
        Automatically registers all predefined event handlers.
        """
        self._handlers: Dict[str, List[WebhookEventHandler]] = {}
        self._register_handlers()

    def _register_handlers(self):
        """
        Dynamically register all available webhook event handlers.

        Iterates through a list of handler instances, mapping each to its
        supported event types. Allows multiple handlers per event type.
        """
        handlers = [
            SubscriptionCreatedHandler(),
            SubscriptionUpdatedHandler(),
            SubscriptionDeletedHandler(),
            PaymentSucceededHandler(),
            # Add more handlers here
        ]

        for handler in handlers:
            for event_type in handler.event_types:
                if event_type not in self._handlers:
                    self._handlers[event_type] = []
                self._handlers[event_type].append(handler)

    def route_event(self, event_type: str, event_data: Dict[str, Any]) -> bool:
        """
        Route an incoming webhook event to its appropriate handler(s).

        Args:
            event_type (str): The type of Stripe webhook event
                (e.g., "customer.subscription.created")
            event_data (Dict[str, Any]): Complete event data from Stripe

        Returns:
            bool: True if all handlers processed the event successfully,
                  False if any handler failed

        Detailed workflow:
        - Find all handlers registered for the specific event type
        - Attempt to process the event with each handler
        - Aggregate success status across all handlers
        - Log any errors encountered during processing
        """
        handlers = self._handlers.get(event_type, [])

        if not handlers:
            logger.warning(f"No handler registered for event: {event_type}")
            return False

        success = True
        for handler in handlers:
            try:
                result = handler.handle(event_data)
                success = success and result
            except Exception as e:
                logger.error(f"Error in handler {handler.__class__.__name__}: {str(e)}")
                success = False

        return success
