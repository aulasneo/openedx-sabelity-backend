"""
Database models for openedx_sabelity_backend.
"""
# from django.db import models
from model_utils.models import TimeStampedModel


class user_subscription(TimeStampedModel):
    """
    Placeholder subscription model for future plugin data.

    .. no_pii:
    """

    # TODO: add field definitions

    def __str__(self):
        """
        Get a string representation of this model instance.
        """
        # TODO: return a string appropriate for the data fields
        return '<user_subscription, ID: {}>'.format(self.id)
