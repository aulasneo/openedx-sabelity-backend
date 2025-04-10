from abc import ABC, abstractmethod
from typing import Dict, Any, List
import logging

logger = logging.getLogger(__name__)


class ApiCallerInterface(ABC):
    """
    Base interface for all services that interact with the API.
    Defines the contract that all specific implementations must follow.
    """

    @abstractmethod
    def initialize(self) -> None:
        """
        Initializes the  configuration.

        This method should handle setting up the API key and any
        other configuration parameters needed for the API connection.
        """
        pass

    @abstractmethod
    def create(self, **kwargs) -> Dict[str, Any]:
        """
        Creates a resource.

        Args:
            **kwargs: Keyword arguments containing the properties for the resource to be created.

        Returns:
            Dict[str, Any]: The created resource data returned.
        """
        pass

    @abstractmethod
    def retrieve(self, resource_id: str) -> Dict[str, Any]:
        """
        Retrieves a specific resource.

        Args:
            resource_id (str): The unique identifier of the resource to retrieve.

        Returns:
            Dict[str, Any]: The retrieved resource data.
        """
        pass

    @abstractmethod
    def update(self, resource_id: str, **kwargs) -> Dict[str, Any]:
        """
        Updates a specific resource.

        Args:
            resource_id (str): The unique identifier of the resource to update.
            **kwargs: Keyword arguments containing the properties to update.

        Returns:
            Dict[str, Any]: The updated resource data.
        """
        pass

    @abstractmethod
    def delete(self, resource_id: str) -> Dict[str, Any]:
        """
        Deletes a specific resource.

        Args:
            resource_id (str): The unique identifier of the resource to delete.

        Returns:
            Dict[str, Any]: The deletion response data.
        """
        pass

    @abstractmethod
    def list(self, **kwargs) -> List[Dict[str, Any]]:
        """
        Lists resources with optional filters.

        Args:
            **kwargs: Keyword arguments for filtering, pagination, and sorting.

        Returns:
            List[Dict[str, Any]]: A list of resource data matching the criteria.
        """
        pass


class WebhookEventHandler(ABC):
    """
    Base interface for all webhook event handlers.
    Each type of event will have its own dedicated handler.
    """

    @abstractmethod
    def handle(self, event_data: Dict[str, Any]) -> bool:
        """
        Processes a webhook event.

        Args:
            event_data: The event data received from Stripe

        Returns:
            bool: True if the event was processed successfully, False otherwise
        """
        pass

    @property
    @abstractmethod
    def event_types(self) -> List[str]:
        """
        Returns the list of event types this handler can process.

        Returns:
            List[str]: List of event types (e.g., ["customer.subscription.created"])
        """
        pass

