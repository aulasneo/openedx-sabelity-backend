from typing import List

from typing import Dict, Any, Optional
import stripe
from django.contrib.auth import get_user_model

from openedx_sabelity_backend.stripe.api_caller import BaseStripeService
from openedx_sabelity_backend.stripe.services.customer import CustomerService

User = get_user_model()


class SubscriptionService(BaseStripeService):
    """
    Stripe Subscription Management Service.

    Specialized service for creating and managing Stripe subscriptions,
    utilizing existing customer IDs.

    Key Responsibilities:
    - Create subscriptions for existing customers
    - Manage subscription changes (update, cancel, pause)
    - Retrieve subscription information
    - Modify subscription plans

    Dependencies:
    - Utilizes CustomerService for user-customer verifications
    """

    def __init__(self):
        """
        Initialize the SubscriptionService.

        Sets up:
        - Base Stripe subscription service
        - Customer service for user-customer management
        """
        super().__init__(stripe.Subscription)
        self.customer_service = CustomerService()

    def create_subscription(
        self,
        customer_id: str,
        price_id: str,
        quantity: int = 1,
        trial_days: Optional[int] = None,
        metadata: Optional[Dict[str, str]] = None,
        payment_behavior: str = 'default_incomplete',
        collection_method: str = 'charge_automatically',
        automatic_tax: bool = False
    ) -> Dict[str, Any]:
        """
        Create a subscription for an existing Stripe customer.

        Args:
            customer_id (str): Stripe customer ID
            price_id (str): Stripe price ID for the subscription
            quantity (int, optional): Number of subscription units. Defaults to 1.
            trial_days (int, optional): Number of free trial days. Defaults to None.
            metadata (Dict[str, str], optional): Additional metadata to attach to the subscription
            payment_behavior (str, optional): Payment behavior. Defaults to 'default_incomplete'.
            collection_method (str, optional): Collection method. Defaults to 'charge_automatically'.
            automatic_tax (bool, optional): Whether to automatically calculate taxes. Defaults to False.

        Returns:
            Dict[str, Any]: Created Stripe subscription details

        Workflow:
        1. Verify customer exists
        2. Construct subscription parameters
        3. Add specific metadata
        4. Configure optional trial period
        5. Create and return subscription
        """
        # Construct base subscription parameters
        params = {
            'customer': customer_id,
            'items': [{
                'price': price_id,
                'quantity': quantity,
            }],
            'payment_behavior': payment_behavior,
            'collection_method': collection_method,
        }

        # Configure automatic tax if needed
        if automatic_tax:
            params['automatic_tax'] = {'enabled': True}

        # Add metadata if provided
        if metadata:
            params['metadata'] = metadata

        # Configure trial period if specified
        if trial_days:
            params['trial_period_days'] = trial_days

        # Create and return subscription
        return self.create(**params)

    def retrieve_subscription(self, subscription_id: str) -> Dict[str, Any]:
        """
        Retrieve a Stripe subscription by its unique identifier.

        Args:
            subscription_id (str): Unique identifier for the subscription

        Returns:
            Dict[str, Any]: Complete details of the requested subscription
        """
        return self.retrieve(subscription_id)

    def update_subscription(
        self,
        subscription_id: str,
        **kwargs
    ) -> Dict[str, Any]:
        """
        Update an existing Stripe subscription.

        Args:
            subscription_id (str): ID of the subscription to update
            **kwargs: Parameters to update (e.g., cancel_at_period_end, proration_behavior)

        Returns:
            Dict[str, Any]: Updated subscription details
        """
        return self.update(subscription_id, **kwargs)

    def cancel_subscription(
        self,
        subscription_id: str,
        cancel_at_period_end: bool = False,
        invoice_now: bool = False
    ) -> Dict[str, Any]:
        """
        Cancel an existing Stripe subscription.

        Args:
            subscription_id (str): ID of the subscription to cancel
            cancel_at_period_end (bool, optional): Whether to cancel at the end of the current period.
                Defaults to False (immediate cancellation).
            invoice_now (bool, optional): Whether to invoice immediately. Defaults to False.

        Returns:
            Dict[str, Any]: Canceled subscription details
        """
        if cancel_at_period_end:
            return self.update(subscription_id, cancel_at_period_end=True)
        else:
            params = {}
            if invoice_now:
                params['invoice_now'] = True

            try:
                subscription = self.stripe_class.retrieve(subscription_id)
                return subscription.cancel(**params)
            except Exception as e:
                self._handle_stripe_error(e)

    def list_customer_subscriptions(
        self,
        customer_id: str,
        status: Optional[str] = None,
        limit: int = 10
    ) -> List[Dict[str, Any]]:
        """
        List subscriptions for a specific customer.

        Args:
            customer_id (str): Stripe customer ID
            status (str, optional): Filter by status (active, past_due, canceled, etc.)
            limit (int, optional): Maximum number of subscriptions to return. Defaults to 10.

        Returns:
            List[Dict[str, Any]]: List of subscriptions matching the criteria
        """
        params = {
            'customer': customer_id,
            'limit': limit
        }

        if status:
            params['status'] = status

        return self.list(**params)

    def create_subscription_from_user(
        self,
        user: User,
        price_id: str,
        **kwargs
    ) -> Dict[str, Any]:
        """
        Create a subscription for a user using their customer ID.

        Combines CustomerService functionality with subscription creation.

        Args:
            user (User): Django user to create the subscription for
            price_id (str): Stripe price ID
            **kwargs: Additional arguments for subscription creation

        Returns:
            Dict[str, Any]: Created subscription details

        Workflow:
        1. Get or create Stripe customer for the user
        2. Create subscription using the customer ID
        """
        # Ensure user has a Stripe customer
        customer = self.customer_service.get_or_create_customer(user)

        # Prepare base metadata
        base_metadata = {
            'user_id': str(user.id),
            'username': user.username,
        }

        # Merge with additional metadata if provided
        metadata = kwargs.pop('metadata', {})
        if metadata:
            base_metadata.update(metadata)

        # Create subscription with customer ID
        return self.create_subscription(
            customer_id=customer['id'],
            price_id=price_id,
            metadata=base_metadata,
            **kwargs
        )

    def change_subscription_plan(self, subscription_id, from_price_id, to_price_id, quantity=1,
                                 target_quantity=1,
                                 proration_behavior=True):
        """
        Changes subscription items from one plan to another (works for both upgrades and downgrades)

        Args:
            subscription (dict): The Stripe subscription
            from_price_id (str): The original price ID to change from
            to_price_id (str): The target price ID to change to
            quantity (int): The quantity of items to change
            proration_behavior (str): How to handle proration

        Returns:
            The updated subscription object
        """

        try:
            subscription = self.retrieve_subscription(subscription_id)

            # Find the original item
            from_item = None
            from_item_quantity = 0
            items = subscription['items']['data']
            for item in items:
                if item.price.id == from_price_id:
                    from_item = item.id
                    from_item_quantity = item.quantity
                    break

            if not from_item:
                raise ValueError(f"No subscription item found with price ID {from_price_id}")

            if quantity > from_item_quantity:
                raise ValueError(f"Cannot change {quantity} items when only {from_item_quantity} exist")

            # Check if the target price already exists
            to_item = None
            to_item_quantity = 0

            for item in items:
                if item.price.id == to_price_id:
                    to_item = item.id
                    to_item_quantity = item.quantity
                    break

            # Prepare items array for update
            items = []

            # Handle original item
            if quantity >= from_item_quantity:
                # Remove completely
                items.append({
                    'id': from_item,
                    'deleted': True
                })
            else:
                # Reduce quantity
                items.append({
                    'id': from_item,
                    'quantity': from_item_quantity - quantity
                })

            if to_item:
                # Update existing item
                items.append({
                    'id': to_item,
                    'quantity': to_item_quantity + target_quantity  # Usar target_quantity aquí
                })
            else:
                # Add new item
                items.append({
                    'price': to_price_id,
                    'quantity': target_quantity  # Usar target_quantity aquí
                })

            # Update the subscription
            updated_subscription = self.update(
                subscription_id,
                proration_behavior=proration_behavior,
                items=items
            )
            return updated_subscription

        except stripe.error.StripeError as e:
            self._handle_stripe_error(e)
        except Exception as e:
            self._handle_stripe_error(e)



class SubscriptionItemService(BaseStripeService):

    def __init__(self):
        """
        Initialize the SubscriptionService.

        Sets up:
        - Base Stripe subscription service
        - Customer service for user-customer management
        """
        super().__init__(stripe.SubscriptionItem)


    def add_subscription_item(
        self,
        subscription_id: str,
        price_id: str,
        quantity: int = 1,
    ) -> Dict[str, Any]:
        """
        Add a new item to an existing subscription.

        Args:
            subscription_id (str): Subscription ID
            price_id (str): Price ID for the new item
            quantity (int, optional): Quantity of the new item. Defaults to 1.
            proration_behavior (str, optional): Proration behavior.
                Defaults to 'create_prorations'.

        Returns:
            Dict[str, Any]: The created subscription item
        """
        try:
            return self.create(
                subscription=subscription_id,
                price=price_id,
                quantity=quantity,
                proration_behavior=True
            )
        except Exception as e:
            self._handle_stripe_error(e)

    def update_subscription_item(self, subscription_item_id, quantity):
        """
        Updates an existing subscription item, typically to change quantity

        Args:
            subscription_item_id (str): The ID of the subscription item to update
            quantity (int): The new quantity

        Returns:
            The updated subscription item
        """
        try:
            return self.update(
                subscription_item_id,
                quantity=quantity
            )
        except Exception as e:
            self._handle_stripe_error(e)
