from django.contrib.auth import get_user_model
import logging

from organizations.models import Organization

from openedx_sabelity_backend.models import StripeCustomer
from openedx_sabelity_backend.stripe.services.customer import CustomerService

try:
    # Open edX / Studio model
    from cms.djangoapps.course_creators.models import CourseCreator
except Exception:  # pragma: no cover
    CourseCreator = None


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

        existing_org = (
            Organization.objects.filter(short_name__iexact=username).first()
            or Organization.objects.filter(name__iexact=username).first()
        )

        org_for_user = existing_org

        # Prefer DB lookup to avoid creating objects when we can short-circuit.
        course_creator = getattr(user, "coursecreator", None)
        if course_creator is None and CourseCreator is not None:
            course_creator = CourseCreator.objects.filter(user=user).first()

        stripe_customer = StripeCustomer.objects.filter(user=user).first()

        # If everything already exists, omit any further work.
        if (
            course_creator is not None
            and course_creator.state == status
            and existing_org is not None
            and stripe_customer is not None
            and bool(getattr(stripe_customer, "stripe_customer_id", None))
        ):
            return True

        admin_user = User.objects.filter(is_staff=True).first()

        # 1) Ensure Stripe customer exists and persist mapping
        if stripe_customer is None or not getattr(stripe_customer, "stripe_customer_id", None):
            customer_service = CustomerService()
            customer = customer_service.get_or_create_customer(user)
            StripeCustomer.objects.update_or_create(
                user=user,
                defaults={'stripe_customer_id': customer['id']}
            )

        # 2) Ensure Organization exists (created in uppercase)
        if existing_org is None:
            if username:
                org_for_user, _created = Organization.objects.get_or_create(
                    name=username_upper,
                    short_name=username_upper,
                )
        else:
            org_for_user = existing_org

        # 3) Update CourseCreator status
        if course_creator is None:
            if CourseCreator is None:
                raise AttributeError("CourseCreator model is unavailable in this environment")
            course_creator, created_cc = CourseCreator.objects.get_or_create(user=user)

            # On creation: restrict to user's org only.
            if created_cc:
                if hasattr(course_creator, "all_organizations"):
                    course_creator.all_organizations = False

                if org_for_user is not None and hasattr(course_creator, "organizations"):
                    try:
                        course_creator.organizations.set([org_for_user])
                    except Exception:
                        # If the relation name differs in this environment, ignore.
                        pass

        if course_creator.state == status:
            return True

        course_creator.state = status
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


