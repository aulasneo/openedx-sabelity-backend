from django.contrib.auth import get_user_model
import logging

from organizations.models import Organization

from openedx_sabelity_backend.models import StripeCustomer
from openedx_sabelity_backend.stripe.services.customer import CustomerService

try:
    # Open edX / Studio model
    from cms.djangoapps.course_creators.models import CourseCreator, send_user_notification
except Exception:  # pragma: no cover
    CourseCreator = None
    send_user_notification = None


logger = logging.getLogger(__name__)
User = get_user_model()


def update_course_creator_status(user, status='granted'):
    """
    Ensures Stripe customer + Organization exist and updates CourseCreator status.

    This centralizes the side-effects previously handled in the signal:
    - Create/get Stripe customer and persist it in StripeCustomer
    - Create/get Organization for the user
    - Update CourseCreator state (and set the required admin field)

    Args:
        user: User instance (recommended) or user id
        status: The desired CourseCreator state (default: 'granted')

    Returns:
        bool: True if the operation was successful, False otherwise
    """
    try:
        if not hasattr(user, "pk"):
            user = User.objects.get(pk=user)

        username = user.username or ""
        username_upper = username.upper()

        # 1) Ensure Organization exists (created in uppercase)
        org_for_user = (
            Organization.objects.filter(short_name__iexact=username).first()
            or Organization.objects.filter(name__iexact=username).first()
        )
        if org_for_user is None and username:
            org_for_user, _created = Organization.objects.get_or_create(
                name=username_upper,
                short_name=username_upper,
            )

        # 2) Ensure Stripe customer exists and persist mapping
        stripe_customer = StripeCustomer.objects.filter(user=user).first()
        stripe_ready = stripe_customer is not None and bool(
            getattr(stripe_customer, "stripe_customer_id", None)
        )
        if not stripe_ready:
            customer_service = CustomerService()
            customer = customer_service.get_or_create_customer(user)
            StripeCustomer.objects.update_or_create(
                user=user,
                defaults={'stripe_customer_id': customer['id']}
            )
            stripe_ready = True

        # 3) Ensure CourseCreator exists and is scoped to user's organization
        if CourseCreator is None:
            raise AttributeError("CourseCreator model is unavailable in this environment")

        course_creator = CourseCreator.objects.filter(user=user).first()
        created_cc = False
        if course_creator is None:
            course_creator = CourseCreator.objects.create(user=user)
            created_cc = True

        org_assigned = True
        if org_for_user is not None:
            org_assigned = course_creator.organizations.filter(pk=org_for_user.pk).exists()

        already_ok = (
            course_creator.state == status
            and course_creator.all_organizations is False
            and org_assigned
            and stripe_ready
        )
        if already_ok:
            return True

        # Ensure the user is NOT granted access to all orgs
        needs_save = False
        if course_creator.all_organizations is not False:
            course_creator.all_organizations = False
            needs_save = True

        # Ensure org assignment
        if org_for_user is not None and not org_assigned:
            if created_cc:
                course_creator.organizations.set([org_for_user])
            else:
                course_creator.organizations.add(org_for_user)

        # Ensure desired state
        if course_creator.state != status:
            course_creator.state = status
            needs_save = True

        if needs_save:
            admin_user = User.objects.filter(is_staff=True).first()
            if admin_user is None:
                raise RuntimeError(
                    "No staff user found (required as CourseCreator.admin for post_save side-effects)"
                )

            # Prevent course_creators.admin email rendering in contexts where template
            # variables like `site` may be missing (e.g., running from shell/task).
            if send_user_notification is not None:
                for receiver_function in send_user_notification._live_receivers(CourseCreator):
                    if receiver_function.__module__ == 'cms.djangoapps.course_creators.admin':
                        send_user_notification.disconnect(receiver_function, sender=CourseCreator)

            course_creator.admin = admin_user
            course_creator.save()
            course_creator.refresh_from_db()

        return True
    except Exception as e:
        logger.error(f"Error: {str(e)}")
        raise


def extract_subscription_id(invoice):
    line_items = getattr(invoice.lines, "data", None)

    if not line_items:
        return None

    for line in line_items:
        parent = getattr(line, "parent", None)
        if parent and parent.get("type") == "subscription_item_details":
            subscription_details = parent.get("subscription_item_details")
            if subscription_details:
                return subscription_details.get("subscription")

    return None


