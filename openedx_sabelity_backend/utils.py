from django.contrib.auth import get_user_model
import logging


logger = logging.getLogger(__name__)
User = get_user_model()


def update_course_creator_status(user, status='granted'):
    """
    Update or create a CourseCreator entry for a user with the specified status.
    This function properly sets the admin attribute required by the post_save signal.

    Args:
        user: The User ID of the object whose CourseCreator status should be updated
        status: The desired CourseCreator state (default: 'granted')

    Returns:
        bool: True if the operation was successful, False otherwise
    """
    try:
        admin_user = User.objects.filter(is_staff=True).first()
        course_creator = user.coursecreator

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


