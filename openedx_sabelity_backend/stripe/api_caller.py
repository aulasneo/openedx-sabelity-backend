from typing import Optional, Type, Dict, Any, List
import stripe

from django.conf import settings

from openedx_sabelity_backend.base_interfaces import ApiCallerInterface



class BaseStripeService(ApiCallerInterface):
    """
    Base implementation of the Stripe service that provides common functionality
    for interacting with the Stripe API.

    This class combines the functionality of BaseStripeService and GenericStripeService
    into a single, unified implementation that can be used with any Stripe resource.

    It handles initialization, error management, and provides CRUD operations for
    Stripe resources.

    Attributes:
        stripe_class: The Stripe API resource class to use (e.g., stripe.Customer,
                      stripe.PaymentIntent)
    """

    def __init__(self, stripe_class: Optional[Type] = None):
        """
        Initialize the Stripe service with an optional resource class.

        Args:
            stripe_class: The Stripe API resource class to use for operations.
                          If None, the class will need to be set before performing
                          resource operations.
        """
        self.stripe_class = stripe_class
        self.initialize()
        STRIPE_PUBLIC_KEY = 'sk_test_51RBLmaPNzaCtIkjRdXYr7RxdE9vuJfyBhGugHKyO5MPeZrgQM9fQAb0qHhOrBmcmsS049kw0wgm2FLi86ocIY7Yb00iQnb10Sb'

    def initialize(self) -> None:
        """
        Configure the Stripe API key from Django settings and set additional
        configuration options.
        """
        stripe.api_key = getattr(settings, 'STRIPE_SECRET_KEY', 'pk_test_51RBLmaPNzaCtIkjRKaIMtok7DJbAu6icxJJkjyygxlBgmn4sHReYAHPkDT5HPDYnjr1wMLMZtFvp47hKIDgOnCkq009iPAt1A9')
        # Optional additional configuration
        stripe.api_version = getattr(settings, 'STRIPE_API_VERSION', '2023-10-16')

    def _handle_stripe_error(self, error: Exception) -> None:
        """
        Handle Stripe API errors consistently by logging them and raising
        appropriate exceptions.

        This method categorizes different types of Stripe errors and logs them
        with appropriate severity levels.

        Args:
            error: The exception raised by the Stripe API

        Raises:
            The original exception after logging it
        """
        import logging
        logger = logging.getLogger(__name__)

        # Log the error
        logger.error(f"Stripe Error: {str(error)}")

        # Custom handling based on error type
        if isinstance(error, stripe.error.CardError):
            # Customer card error
            logger.warning(f"Card error: {error.user_message}")
        elif isinstance(error, stripe.error.RateLimitError):
            # Too many requests made to the API
            logger.warning("Rate limit exceeded on Stripe API")
        elif isinstance(error, stripe.error.InvalidRequestError):
            # Invalid parameters were supplied to Stripe's API
            logger.warning(f"Invalid Stripe request: {error.param}")
        elif isinstance(error, stripe.error.AuthenticationError):
            # Authentication with Stripe's API failed
            logger.critical("Authentication error with Stripe")
        elif isinstance(error, stripe.error.APIConnectionError):
            # Network communication with Stripe failed
            logger.error("Connection error with Stripe API")
        elif isinstance(error, stripe.error.StripeError):
            # Generic Stripe error
            logger.error("Generic Stripe error")
        else:
            # Other error
            logger.error("Unexpected error communicating with Stripe")

        # Re-raise the error to be handled by upper layers
        raise error

    def create(self, **kwargs) -> Dict[str, Any]:
        """
        Create a resource in Stripe.

        Args:
            **kwargs: Keyword arguments containing the properties for the resource

        Returns:
            Dict[str, Any]: The created resource data

        Raises:
            Exception: If the Stripe API returns an error
        """
        try:
            return self.stripe_class.create(**kwargs)
        except Exception as e:
            self._handle_stripe_error(e)

    def retrieve(self, resource_id: str) -> Dict[str, Any]:
        """
        Retrieve a specific resource from Stripe.

        Args:
            resource_id: The unique identifier of the resource to retrieve

        Returns:
            Dict[str, Any]: The retrieved resource data

        Raises:
            Exception: If the Stripe API returns an error
        """
        try:
            return self.stripe_class.retrieve(resource_id)
        except Exception as e:
            self._handle_stripe_error(e)

    def update(self, resource_id: str, **kwargs) -> Dict[str, Any]:
        """
        Update a specific resource in Stripe.

        Args:
            resource_id: The unique identifier of the resource to update
            **kwargs: Keyword arguments containing the properties to update

        Returns:
            Dict[str, Any]: The updated resource data

        Raises:
            Exception: If the Stripe API returns an error
        """
        try:
            instance = self.stripe_class.retrieve(resource_id)
            for key, value in kwargs.items():
                setattr(instance, key, value)
            return instance.save()
        except Exception as e:
            self._handle_stripe_error(e)

    def delete(self, resource_id: str) -> Dict[str, Any]:
        """
        Delete a specific resource in Stripe.

        Args:
            resource_id: The unique identifier of the resource to delete

        Returns:
            Dict[str, Any]: The deletion response data

        Raises:
            Exception: If the Stripe API returns an error
        """
        try:
            instance = self.stripe_class.retrieve(resource_id)
            return instance.delete()
        except Exception as e:
            self._handle_stripe_error(e)

    def list(self, **kwargs) -> List[Dict[str, Any]]:
        """
        List Stripe resources with optional filters.

        Args:
            **kwargs: Keyword arguments for filtering, pagination, and sorting

        Returns:
            List[Dict[str, Any]]: A list of resource data matching the criteria

        Raises:
            Exception: If the Stripe API returns an error
        """
        try:
            return self.stripe_class.list(**kwargs)
        except Exception as e:
            self._handle_stripe_error(e)
