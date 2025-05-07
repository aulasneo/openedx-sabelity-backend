from datetime import datetime

import logging
from typing import Dict, Any, List

from django.contrib.auth import get_user_model

from openedx_sabelity_backend.base_interfaces import WebhookEventHandler
from openedx_sabelity_backend.models import PaymentRecord, UserSubscription, StripeCustomer, Plan, Product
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
            user_id = strip_user.user.id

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
            price_instance = Plan.objects.get(stripe_id=price_id)

            UserSubscription.objects.create(
                customer=strip_user,
                stripe_subscription_id=subscription.get("id"),
                status=subscription.get("status"),
                plan=price_instance,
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
    1. Retrieving the specific subscription with retry mechanism
    2. Updating the subscription status in the local database
    3. Handling changes in subscription plan and course count
    4. Logging the update process for tracking
    """

    # Maximum number of retries
    MAX_RETRIES = 10
    # Time between retries (in seconds)
    RETRY_DELAY = 0.01

    @property
    def event_types(self) -> List[str]:
        return ["customer.subscription.updated"]

    def handle(self, subscription: Dict[str, Any]) -> bool:
        """
        Process a subscription update event with retry mechanism.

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

            user_subscription = None
            retries = 0

            while retries < self.MAX_RETRIES:
                user_subscription = UserSubscription.objects.filter(
                    stripe_subscription_id=subscription_id
                ).first()

                if user_subscription:
                    break

                import time
                time.sleep(self.RETRY_DELAY)
                retries += 1
                logger.info(f"Retry {retries}/{self.MAX_RETRIES} finding subscription {subscription_id}")

            if not user_subscription:
                logger.error(f"Subscription {subscription_id} not found in database after {self.MAX_RETRIES} retries")
                return False

            # Save the previous status before updating
            old_status = user_subscription.status

            # Update status
            user_subscription.status = status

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
            status = subscription.get("status")
            # Mark subscription as canceled in database
            user_subscription = UserSubscription.objects.filter(
                stripe_subscription_id=subscription_id
            ).first()

            if not user_subscription:
                logger.error(f"Subscription {subscription_id} not found in database")
                return False

            # Save current course count before updating
            old_courses_count = user_subscription.get_courses_count()

            # Update status and save cancellation date
            user_subscription.status = "canceled"
            user_subscription.canceled_at = datetime.fromtimestamp(subscription.get("canceled_at"))
            user_subscription.save()

            # Manage course inventory for canceled subscription
            # TODO: What happens with course when subscription or item is cancenlled
            # inventory_service = CourseInventoryFactory()
            # success, message = inventory_service.manage_courses_on_subscription_change(
            #     str(user_subscription.id),
            #     old_courses_count,
            #     0  # New course count is zero since subscription is canceled
            # )

            # if not success:
            #     logger.warning(
            #         f"Issue managing course inventory for canceled subscription {subscription_id}: {message}")
            # else:
            #     logger.info(f"Course inventory updated for canceled subscription. {message}")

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

    # Maximum number of retries
    MAX_RETRIES = 10
    # Time between retries (in seconds)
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

                import time
                time.sleep(self.RETRY_DELAY)
                retries += 1
                logger.info(f"Retry {retries}/{self.MAX_RETRIES} finding subscription {subscription_id}")

            if not user_subscription:
                logger.error(f"Subscription {subscription_id} not found in database after {self.MAX_RETRIES} retries")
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
        Optional: Save the event to process later with a scheduled task
        """
        # Implement a Celery task to save if payment not change
        # Example:
        # PendingPaymentEvent.objects.create(
        #     subscription_id=subscription_id,
        #     invoice_id=invoice.get("id"),
        #     invoice_data=invoice,
        #     retries=0
        # )
        logger.warning(f"Payment for subscription {subscription_id} saved for later processing")


class ProductCreatedHandler(WebhookEventHandler):
    """
    Handler for 'product.created' webhook events.

    This handler processes new Stripe product events by:
    1. Extracting product information from the event
    2. Creating a database record for the new product
    3. Logging the process for tracking and debugging
    """

    @property
    def event_types(self) -> List[str]:
        return ["product.created"]

    def handle(self, product: Dict[str, Any]) -> bool:
        """
        Process a new product creation event.

        Args:
            product (Dict[str, Any]): Stripe webhook event data containing
                product details

        Returns:
            bool: True if the product was successfully processed,
                  False otherwise
        """
        try:
            # Extract product information
            product_id = product.get("id")
            name = product.get("name")
            description = product.get("description")
            active = product.get("active", True)

            # Extract courses_count from metadata
            metadata = product.get("metadata", {})
            courses_count = 0  # Default value

            # Try to get courses_count from metadata
            if metadata and "courses_count" in metadata:
                try:
                    courses_count = int(metadata["courses_count"])
                except (ValueError, TypeError):
                    logger.warning(
                        f"Invalid courses_count value in product {product_id} metadata: {metadata.get('courses_count')}"
                    )

            # Create new product
            Product.objects.create(
                stripe_id=product_id,
                name=name,
                description=description,
                active=active,
                # Note: courses_count needs to be set from somewhere else
                # as it's not part of the standard Stripe product data
                courses_count=courses_count
            )

            logger.info(f"Product {product_id} created successfully")
            return True

        except Exception as e:
            logger.error(f"Error processing product.created: {str(e)}")
            return False


class PriceCreatedHandler(WebhookEventHandler):
    """
    Handler for 'price.created' webhook events.

    This handler processes new Stripe price events by:
    1. Extracting price information from the event
    2. Finding the associated product
    3. Creating a database record for the new price/plan
    4. Logging the process for tracking and debugging
    """

    @property
    def event_types(self) -> List[str]:
        return ["price.created"]

    def handle(self, price: Dict[str, Any]) -> bool:
        """
        Process a new price creation event.

        Args:
            price (Dict[str, Any]): Stripe webhook event data containing
                price details

        Returns:
            bool: True if the price was successfully processed,
                  False otherwise
        """
        try:
            # Extract price information
            price_id = price.get("id")
            product_id = price.get("product")
            currency = price.get("currency", "usd")
            unit_amount = price.get("unit_amount", 0)
            active = price.get("active", True)

            # Get recurring information
            recurring = price.get("recurring", {})
            billing_cycle = recurring.get("interval", "month")

            # Check if product exists
            try:
                product = Product.objects.get(stripe_id=product_id)
            except Product.DoesNotExist:
                logger.error(f"Product {product_id} not found for price {price_id}")
                return False

            # Create new plan
            Plan.objects.create(
                stripe_id=price_id,
                product=product,
                currency=currency,
                billing_cycle=billing_cycle,
                unit_amount=unit_amount,
                active=active
            )

            logger.info(f"Price {price_id} created successfully for product {product_id}")
            return True

        except Exception as e:
            logger.error(f"Error processing price.created: {str(e)}")
            return False


class PriceUpdatedHandler(WebhookEventHandler):
    """
    Handler for 'price.updated' webhook events.

    This handler processes updated Stripe price events by:
    1. Finding the existing plan in the database
    2. Updating price/plan information
    3. Saving changes and logging the update
    """

    @property
    def event_types(self) -> List[str]:
        return ["price.updated"]

    def handle(self, price: Dict[str, Any]) -> bool:
        """
        Process a price update event.

        Args:
            price (Dict[str, Any]): Stripe webhook event data containing
                updated price details

        Returns:
            bool: True if the price was successfully updated,
                  False otherwise
        """
        try:
            # Extract price information
            price_id = price.get("id")
            product_id = price.get("product")
            currency = price.get("currency", "usd")
            unit_amount = price.get("unit_amount", 0)
            active = price.get("active", True)

            # Get recurring information
            recurring = price.get("recurring", {})
            billing_cycle = recurring.get("interval", "month")

            # Extract additional metadata if available
            metadata = price.get("metadata", {})

            # Find existing plan
            existing_plan = Plan.objects.filter(stripe_id=price_id).first()
            if not existing_plan:
                logger.error(f"Price {price_id} not found for update")
                return False

            # Update basic fields
            existing_plan.currency = currency
            existing_plan.unit_amount = unit_amount
            existing_plan.billing_cycle = billing_cycle
            existing_plan.active = active

            # If the product ID changed, update the product relationship
            if product_id and product_id != existing_plan.product.stripe_id:
                try:
                    new_product = Product.objects.get(stripe_id=product_id)
                    existing_plan.product = new_product
                except Product.DoesNotExist:
                    logger.error(f"Product {product_id} not found for price {price_id} update")
                    # Continue with other updates even if product not found

            # Save changes
            existing_plan.save()
            logger.info(f"Price {price_id} updated successfully")
            return True

        except Exception as e:
            logger.error(f"Error processing price.updated: {str(e)}")
            return False


class ProductUpdatedHandler(WebhookEventHandler):
    """
    Handler for 'product.updated' webhook events.

    This handler processes updated Stripe product events by:
    1. Finding the existing product in the database
    2. Updating product information including metadata
    3. Saving changes and logging the update
    """

    @property
    def event_types(self) -> List[str]:
        return ["product.updated"]

    def handle(self, product: Dict[str, Any]) -> bool:
        """
        Process a product update event.

        Args:
            product (Dict[str, Any]): Stripe webhook event data containing
                updated product details

        Returns:
            bool: True if the product was successfully updated,
                  False otherwise
        """
        try:
            # Extract product information
            product_id = product.get("id")
            name = product.get("name")
            description = product.get("description")
            active = product.get("active", True)

            # Extract courses_count from metadata
            metadata = product.get("metadata", {})

            # Find existing product
            existing_product = Product.objects.filter(stripe_id=product_id).first()
            if not existing_product:
                logger.error(f"Product {product_id} not found for update")
                return False

            # Update basic fields
            existing_product.name = name
            existing_product.description = description
            existing_product.active = active

            # Update courses_count if present in metadata
            if metadata and "courses_count" in metadata:
                try:
                    existing_product.courses_count = int(metadata["courses_count"])
                except (ValueError, TypeError):
                    logger.warning(
                        f"Invalid courses_count value in product {product_id} metadata: {metadata.get('courses_count')}"
                    )

            # Save changes
            existing_product.save()
            logger.info(
                f"Product {product_id} updated successfully with courses_count: {existing_product.courses_count}")
            return True

        except Exception as e:
            logger.error(f"Error processing product.updated: {str(e)}")
            return False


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
            ProductCreatedHandler(),
            PriceCreatedHandler(),
            ProductUpdatedHandler(),
            PriceUpdatedHandler(),
            # Add more handlers here
        ]

        for handler in handlers:
            for event_type in handler.event_types:
                if event_type not in self._handlers:
                    self._handlers[event_type] = []
                self._handlers[event_type].append(handler)

    def route_event(self, event_type: str, event_data: Dict[str, Any]) -> str:
        """
        Route an incoming webhook event to its appropriate handler(s).

        Args:
            event_type (str): The type of Stripe webhook event
                (e.g., "customer.subscription.created")
            event_data (Dict[str, Any]): Complete event data from Stripe

        Returns:
            str: return status event,

        Detailed workflow:
        - Find all handlers registered for the specific event type
        - Attempt to process the event with each handler
        - Aggregate success status across all handlers
        - Log any errors encountered during processing
        """
        handlers = self._handlers.get(event_type, [])

        if not handlers:
            logger.warning(f"No handler registered for event: {event_type}")
            status = "no_handler_registered"
            return status

        status = "success"
        for handler in handlers:
            try:
                result = handler.handle(event_data)
                if result:
                    status = "success"
                else:
                    status = "failure"
            except Exception as e:
                logger.error(f"Error in handler {handler.__class__.__name__}: {str(e)}")
                status = "failure"

        return status
