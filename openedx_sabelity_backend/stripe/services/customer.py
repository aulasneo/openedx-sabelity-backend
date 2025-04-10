from typing import Dict, Any
from django.contrib.auth import get_user_model
import stripe

from openedx_sabelity_backend.stripe.api_caller import BaseStripeService

User = get_user_model()


class CustomerService(BaseStripeService):
    """
    Stripe Customer Management Service.

    This service provides methods for creating, retrieving, and managing
    Stripe customer objects associated with Django users. It handles:
    - Customer creation
    - Customer lookup
    - Payment method management
    - Metadata association

    Key features:
    - Seamless integration between Django User model and Stripe Customer
    - Automatic metadata mapping
    - Idempotent customer creation
    """

    def __init__(self):
        """
        Initialize the CustomerService.

        Sets up the base Stripe service with the Customer resource,
        enabling all standard Stripe customer-related operations.
        """
        super().__init__(stripe.Customer)

    def create_customer(self, user: User) -> Dict[str, Any]:
        """
        Create a new Stripe customer for a Django user.

        This method generates a Stripe customer with:
        - User's email
        - Constructed full name (or username)
        - Metadata linking to Django user

        Args:
            user (User): Django user model instance

        Returns:
            Dict[str, Any]: Stripe customer object details

        Workflow:
        - Construct full name from first and last name
        - Fallback to username if no full name
        - Create Stripe customer with user details
        - Attach user ID and username as metadata
        """
        full_name = f"{user.first_name} {user.last_name}".strip()
        name = full_name if full_name else user.username

        return self.create(
            email=user.email,
            name=name,
            metadata={
                'user_id': str(user.id),
                'username': user.username
            }
        )

    def get_or_create_customer(self, user: User) -> Dict[str, Any]:
        """
        Retrieve an existing Stripe customer or create a new one.

        Implements an idempotent customer retrieval process:
        1. Search for existing customer by email
        2. Verify customer matches the specific user via metadata
        3. Create new customer if no match found

        Args:
            user (User): Django user model instance

        Returns:
            Dict[str, Any]: Existing or newly created Stripe customer object

        Key behaviors:
        - Prevents duplicate customer creation
        - Ensures 1:1 mapping between Django user and Stripe customer
        - Uses email and user ID for precise matching
        """
        # Search by email
        customers = self.list(
            limit=1,
            email=user.email,
        )

        # Check for customer with matching user_id
        for customer in customers.get('data', []):
            if customer.get('metadata', {}).get('user_id') == str(user.id):
                return customer

        # Create new customer if no match found
        return self.create_customer(user)

    def add_payment_method(self, stripe_customer_id: str, payment_method_id: str) -> Dict[str, Any]:
        """
        Attach a new payment method to a Stripe customer.

        Args:
            stripe_customer_id (str): Unique Stripe customer identifier
            payment_method_id (str): Unique Stripe payment method identifier

        Returns:
            Dict[str, Any]: Attached payment method details

        Key operations:
        - Links payment method to specific customer
        - Enables future charging capabilities
        """
        return stripe.PaymentMethod.attach(
            payment_method_id,
            customer=stripe_customer_id
        )

    def set_default_payment_method(self, stripe_customer_id: str, payment_method_id: str) -> Dict[str, Any]:
        """
        Set a specific payment method as the customer's default.

        Args:
            stripe_customer_id (str): Unique Stripe customer identifier
            payment_method_id (str): Unique Stripe payment method identifier

        Returns:
            Dict[str, Any]: Updated customer object with new default payment method

        Key operations:
        - Updates customer's invoice settings
        - Sets default payment method for future transactions
        """
        return self.update(
            stripe_customer_id,
            invoice_settings={
                'default_payment_method': payment_method_id
            }
        )
