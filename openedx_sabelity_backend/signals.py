from django.dispatch import receiver
from openedx_sabelity_backend.models import StripeCustomer
from openedx_sabelity_backend.stripe.services.customer import CustomerService

import logging
from cms.djangoapps.course_creators.models import send_admin_notification, CourseCreator
from organizations.models import Organization, OrganizationCourse
from django.db import transaction

from openedx_sabelity_backend.utils import update_course_creator_status

logger = logging.getLogger(__name__)


for receiver_function in send_admin_notification._live_receivers(CourseCreator):
    if receiver_function.__module__ == 'cms.djangoapps.course_creators.admin':
        send_admin_notification.disconnect(receiver_function, sender=CourseCreator)
        logger.info("The original recipient of send_admin_notification has been disconnected.")


@receiver(send_admin_notification, sender=CourseCreator,
          dispatch_uid="custom_admin_notification_handler")
def custom_admin_notification_handler(sender, **kwargs):
    """
    Handler for admin notifications that ensures every notified user
    has a corresponding Stripe customer.

    This creates a seamless integration between user notifications
    and Stripe customer management.

    Args:
        sender: The sender of the signal (CourseCreator)
        **kwargs: Additional arguments, including the user being notified
    """

    user = kwargs['user']
    logger.info("Sabelity admin notification triggered for user: %s", user.email)

    # Initialize the CustomerService
    customer_service = CustomerService()

    try:
        # Check if user already has a Stripe customer or create one
        customer = customer_service.get_or_create_customer(user)

        # Store the customer ID in the StripeCustomer model
        stripe_customer, created = StripeCustomer.objects.update_or_create(
            user=user,
            defaults={'stripe_customer_id': customer['id']}
        )
        transaction.on_commit(lambda: update_course_creator_status(user, 'granted'))

        Organization.objects.get_or_create(name=user.username, short_name=user.username)

        if created:
            logger.info(f"Created new StripeCustomer record for {user.email} with ID: {customer['id']}")
        else:
            logger.info(f"Updated existing StripeCustomer record for {user.email}")

    except Exception as e:
        # Log error but don't prevent the notification from being processed
        logger.error(f"Error managing Stripe customer for user {user.email}: {str(e)}")
