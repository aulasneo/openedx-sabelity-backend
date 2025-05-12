from typing import Dict, Any, Optional, List
from django.contrib.auth import get_user_model
import stripe

from openedx_sabelity_backend.models import Product, Plan
from openedx_sabelity_backend.stripe.api_caller import BaseStripeService
from openedx_sabelity_backend.stripe.services.customer import CustomerService

User = get_user_model()


class CheckoutSessionService(BaseStripeService):
    """
    Stripe Checkout Session Management Service.

    Specialized service for creating and managing Stripe checkout sessions,
    with a primary focus on subscription-based checkouts.

    Key Responsibilities:
    - Create checkout sessions for subscriptions
    - Handle plan-specific checkout configurations
    - Manage user-to-customer mapping
    - Generate checkout URLs for course subscription plans

    Dependencies:
    - Utilizes CustomerService for user-customer synchronization
    - Integrates with Django settings for plan configurations
    """

    def __init__(self):
        """
        Initialize the CheckoutSessionService.`

        Sets up:
        - Base Stripe checkout session service
        - Customer service for user-customer management
        """
        super().__init__(stripe.checkout.Session)
        self.customer_service = CustomerService()

    def create_subscription_checkout(
        self,
        user: User,
        price_id: str,
        success_url: str,
        cancel_url: str,
        quantity: int = 1,
        trial_days: Optional[int] = None,
        metadata: Optional[Dict[str, str]] = None
    ) -> Dict[str, Any]:
        """
        Create a Stripe checkout session for a subscription.

        Comprehensive checkout session creation with multiple configuration options:
        - Ensures user has a Stripe customer profile
        - Supports custom pricing, quantities, and trial periods
        - Allows additional metadata attachment

        Args:
            user (User): Django user initiating the checkout
            price_id (str): Stripe price identifier for the subscription
            success_url (str): Redirect URL after successful checkout
            cancel_url (str): Redirect URL if checkout is canceled
            quantity (int, optional): Number of subscription units. Defaults to 1.
            trial_days (int, optional): Number of free trial days. Defaults to None.
            metadata (Dict[str, str], optional): Additional metadata to attach
                to the checkout session

        Returns:
            Dict[str, Any]: Created Stripe checkout session details

        Workflow:
        1. Retrieve or create Stripe customer for the user
        2. Construct checkout session parameters
        3. Add user-specific metadata
        4. Configure optional trial period
        5. Create and return checkout session
        """
        # Ensure user has a Stripe customer
        customer = self.customer_service.get_or_create_customer(user)

        # Construct base checkout parameters
        params = {
            'customer': customer['id'],
            'payment_method_types': ['card'],
            'line_items': [{
                'price': price_id,
                'quantity': quantity,
            }],
            'mode': 'subscription',
            'success_url': success_url,
            'cancel_url': cancel_url,
            'client_reference_id': str(user.id),
        }

        # Prepare base metadata
        base_metadata = {
            'user_id': str(user.id),
            'username': user.username,
        }

        # Merge with additional metadata if provided
        if metadata:
            base_metadata.update(metadata)

        params['metadata'] = base_metadata

        # Configure trial period if specified
        if trial_days:
            params['subscription_data'] = {
                'trial_period_days': trial_days
            }

        # Create and return checkout session
        return self.create(**params)

    def create_checkout_for_plan(
        self,
        user: User,
        plan_type: str,
        success_url: str,
        cancel_url: str,
        billing_cycle: str = 'month'
    ) -> Dict[str, Any]:
        """
        Create a checkout session for a specific course subscription plan.

        Handles plan-specific checkout creation with dynamic configuration:
        - Retrieves plan details from Django settings
        - Supports multiple billing cycles (month/annual)
        - Provides comprehensive plan information

        Args:
            user (User): Django user initiating the checkout
            plan_type (str): Specific plan identifier
                (e.g., 'plan_1curso', 'plan_3cursos')
            success_url (str): Redirect URL after successful checkout
            cancel_url (str): Redirect URL if checkout is canceled
            billing_cycle (str, optional): Billing frequency.
                Defaults to 'month'.

        Returns:
            Dict[str, Any]: Detailed checkout session information including:
            - Session ID
            - Checkout URL
            - Plan type
            - Billing cycle
            - Number of courses

        Raises:
            ValueError: If an invalid plan or billing cycle is specified

        Workflow:
        1. Validate plan type from settings
        2. Retrieve corresponding price ID
        3. Generate plan-specific metadata
        4. Create checkout session
        5. Return enriched checkout session details
        """

        try:
            product = Product.objects.get(stripe_id=plan_type, active=True)
            price = product.prices.get(billing_cycle=billing_cycle, active=True)

            metadata = {
                'plan_type': plan_type,
                'courses_count': str(product.courses_count),
                'billing_cycle': billing_cycle
            }

            checkout_session = self.create_subscription_checkout(
                user=user,
                price_id=price.stripe_id,
                success_url=success_url,
                cancel_url=cancel_url,
                metadata=metadata
            )

            return {
                'id': checkout_session.id,
                'url': checkout_session.url,
                'plan_type': plan_type,
                'billing_cycle': billing_cycle,
                'courses_count': product.courses_count
            }

        except Product.DoesNotExist:
            raise ValueError(f"Invalid or inactive plan: {plan_type}")
        except Plan.DoesNotExist:
            raise ValueError(f"Invalid or inactive billing cycle: {billing_cycle} for the plan {plan_type}")
        except Exception as e:
            raise ValueError(f"Error creating checkout session: {str(e)}")

    def retrieve_session(self, session_id: str) -> Dict[str, Any]:
        """
        Retrieve a Stripe checkout session by its unique identifier.

        Args:
            session_id (str): Unique identifier for the checkout session

        Returns:
            Dict[str, Any]: Complete details of the requested checkout session

        Use Cases:
        - Verify checkout session status
        - Retrieve additional transaction details
        - Validate completed purchases
        """
        return self.retrieve(session_id)

    def create_checkout_for_multiple_items(
        self,
        user: User,
        items: List[Dict[str, Any]],
        success_url: str,
        cancel_url: str,
        billing_cycle: str = 'month'
    ) -> Dict[str, Any]:
        """
        Creates a checkout session for a subscription with multiple products.

        Args:
            user (User): User initiating the subscription
            items (List[Dict]): List of items for the subscription, each with:
                - price_id: Price ID in Stripe
                - quantity: Quantity (optional, default 1)
            success_url (str): Redirect URL for successful checkout
            cancel_url (str): Redirect URL for cancelled checkout
            billing_cycle (str): Billing cycle (only for metadata)

        Returns:
            Dict[str, Any]: Created checkout session details
        """
        # Get or create Stripe customer for the user
        customer = self.customer_service.get_or_create_customer(user)

        # Prepare items for checkout
        line_items = []

        for item in items:
            plan_type = item.get('plan_type')
            quantity = item.get('quantity', 1)

            product = Product.objects.get(stripe_id=plan_type, active=True)
            price = product.prices.get(billing_cycle=billing_cycle, active=True)
            price_id = price.stripe_id

            if not price_id:
                raise ValueError("Each item must have a price_id")

            # Add directly to the checkout items list
            line_items.append({
                'price': price_id,
                'quantity': quantity
            })

        # Prepare basic metadata
        metadata = {
            'user_id': str(user.id),
            'username': user.username,
            'items_count': str(len(items)),
            'billing_cycle': billing_cycle
        }

        # Configure checkout session parameters
        params = {
            'customer': customer['id'],
            'payment_method_types': ['card'],
            'line_items': line_items,
            'mode': 'subscription',
            'success_url': success_url,
            'cancel_url': cancel_url,
            'client_reference_id': str(user.id),
            'metadata': metadata
        }

        # Create and return checkout session
        try:
            session = self.create(**params)
            return {
                'checkout_url': session.url,
                'session_id': session.id
            }
        except Exception as e:
            self._handle_stripe_error(e)
