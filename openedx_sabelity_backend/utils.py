from typing import Dict, Any, Tuple

from django.contrib.auth import get_user_model
from django.db import transaction
import logging

from openedx_sabelity_backend.models import UserSubscription, CustomerCourse

logger = logging.getLogger(__name__)
User = get_user_model()


class CourseInventoryFactory:
    """
    Service that manages the inventory of available courses for users
    based on their active subscriptions.

    Key responsibilities:
    1. Track course availability for users
    2. Assign courses to users when requested
    3. Manage course allocation across multiple subscriptions
    4. Provide inventory status information
    """

    def get_available_courses_count(self, user_id: int) -> int:
        """
        Calculate how many courses a user has available to assign.

        Args:
            user_id: The user's ID

        Returns:
            int: Number of available course slots
        """
        try:

            # Get all active subscriptions for the user
            active_subscriptions = UserSubscription.objects.filter(
                customer__user__id=user_id,
                status__in=['active', 'trialing']
            )

            # Calculate total courses from all subscriptions
            total_courses = sum(sub.get_courses_count() for sub in active_subscriptions)

            # Count already assigned courses
            assigned_courses_count = CustomerCourse.objects.filter(
                customer__user__id=user_id
            ).count()

            # Available = Total - Assigned
            available_courses = max(0, total_courses - assigned_courses_count)

            logger.debug(
                f"User {user_id} has {total_courses} total courses, "
                f"{assigned_courses_count} assigned, {available_courses} available"
            )

            return available_courses

        except Exception as e:
            logger.error(f"Error calculating available courses for user {user_id}: {str(e)}")
            raise e

    def get_subscription_inventory(self, user_id: int) -> Dict[str, Any]:
        """
        Get detailed inventory information for a user's subscriptions.

        Args:
            user_id: The user's ID

        Returns:
            Dict: Detailed inventory information including:
                - total_courses: Total course slots from all subscriptions
                - assigned_courses: Number of courses already assigned
                - available_courses: Number of courses available to assign
                - subscriptions: List of subscription details
        """
        try:
            # Get user
            user = User.objects.get(id=user_id)

            # Get all active subscriptions
            subscriptions = UserSubscription.objects.filter(
                customer__user=user,
                status__in=['active', 'trialing']
            )

            # Get assigned courses
            assigned_courses = CustomerCourse.objects.filter(customer__user=user)

            # Calculate totals
            total_courses = sum(sub.get_courses_count() for sub in subscriptions)
            assigned_count = assigned_courses.count()
            available_courses = max(0, total_courses - assigned_count)

            # Build subscription details
            subscription_details = []
            for sub in subscriptions:
                subscription_details.append({
                    'id': sub.id,
                    'stripe_subscription_id': sub.stripe_subscription_id,
                    'courses_count': sub.get_courses_count(),
                    'status': sub.status,
                    'created_at': sub.created_at.isoformat(),
                })

            # Build assigned course details
            assigned_course_details = []
            for course in assigned_courses:
                assigned_course_details.append({
                    'id': course.id,
                    'course_id': course.course_id,
                    'assigned_at': course.assigned_at.isoformat(),
                    'subscription_id': course.subscription_id if course.subscription else None,
                })

            return {
                'total_courses': total_courses,
                'assigned_courses_count': assigned_count,
                'available_courses': available_courses,
                'subscriptions': subscription_details,
                'assigned_courses': assigned_course_details,
            }

        except User.DoesNotExist:
            logger.error(f"User {user_id} not found")
            return {
                'total_courses': 0,
                'assigned_courses_count': 0,
                'available_courses': 0,
                'subscriptions': [],
                'assigned_courses': [],
            }
        except Exception as e:
            logger.error(f" for user {user_id}: {str(e)}")
            return {
                'error': str(e),
                'total_courses': 0,
                'assigned_courses_count': 0,
                'available_courses': 0,
                'subscriptions': [],
                'assigned_courses': [],
            }

    @transaction.atomic
    def assign_course(self, user_id: int, course_id: str) -> Tuple[bool, str]:
        """
        Assign a course to a user if they have available course slots.

        Args:
            user_id: The user's ID
            course_id: The course ID to assign

        Returns:
            Tuple[bool, str]: (success, message)
                - success: True if the course was assigned successfully
                - message: Explanation of the result
        """
        try:
            # Check if user exists
            user = User.objects.get(id=user_id)

            # Check if course is already assigned
            if CustomerCourse.objects.filter(user=user, course_id=course_id).exists():
                return False, "Course already assigned to this user"

            # Check if user has available courses
            available_courses = self.get_available_courses_count(user_id)
            if available_courses <= 0:
                return False, "No available course slots"

            # Get active subscriptions
            subscriptions = UserSubscription.objects.filter(
                user=user,
                status__in=['active', 'trialing']
            ).order_by('created_at')

            if not subscriptions:
                return False, "No active subscriptions found"

            # Assign to the oldest subscription first (first in, first out)
            subscription = subscriptions.first()

            # Create the course assignment
            CustomerCourse.objects.create(
                user=user,
                course_id=course_id,
                subscription=subscription
            )

            logger.info(f"Course {course_id} assigned to user {user_id} under subscription {subscription.id}")
            return True, "Course assigned successfully"

        except User.DoesNotExist:
            logger.error(f"User {user_id} not found")
            return False, "User not found"
        except Exception as e:
            logger.error(f"Error assigning course {course_id} to user {user_id}: {str(e)}")
            return False, f"Error: {str(e)}"

    @transaction.atomic
    def unassign_course(self, user_id: int, course_id: str) -> Tuple[bool, str]:
        """
        Unassign a course from a user, freeing up a course slot.

        Args:
            user_id: The user's ID
            course_id: The course ID to unassign

        Returns:
            Tuple[bool, str]: (success, message)
                - success: True if the course was unassigned successfully
                - message: Explanation of the result
        """
        try:
            # Check if user exists
            user = User.objects.get(id=user_id)

            # Find the course assignment
            course_assignment = CustomerCourse.objects.filter(
                user=user,
                course_id=course_id
            ).first()

            if not course_assignment:
                return False, "Course not assigned to this user"

            # Record the subscription for logging
            subscription_id = course_assignment.subscription_id if course_assignment.subscription else None

            # Delete the assignment
            course_assignment.delete()

            logger.info(
                f"Course {course_id} unassigned from user {user_id} "
                f"(was under subscription {subscription_id})"
            )
            return True, "Course unassigned successfully"

        except User.DoesNotExist:
            logger.error(f"User {user_id} not found")
            return False, "User not found"
        except Exception as e:
            logger.error(f"Error unassigning course {course_id} from user {user_id}: {str(e)}")
            return False, f"Error: {str(e)}"

    @transaction.atomic
    def manage_courses_on_subscription_change(self, subscription_id: str,
                                              old_courses_count: int,
                                              new_courses_count: int) -> Tuple[bool, str]:
        """
        Manage course assignments when a subscription changes.

        Args:
            subscription_id: The subscription ID
            old_courses_count: Previous course count
            new_courses_count: New course count

        Returns:
            Tuple[bool, str]: (success, message)
                - success: True if managed successfully
                - message: Explanation of the result
        """
        try:
            # Get the subscription
            subscription = UserSubscription.objects.get(id=subscription_id)
            user = subscription.user

            # If increasing courses, nothing needs to be done
            if new_courses_count >= old_courses_count:
                return True, "Course count increased or unchanged"

            # If decreasing courses, we need to check if we need to unassign courses
            # Calculate how many courses need to be freed
            courses_to_free = old_courses_count - new_courses_count

            # Get total courses from all active subscriptions except this one
            other_subscriptions = UserSubscription.objects.filter(
                user=user,
                status__in=['active', 'trialing']
            ).exclude(id=subscription_id)

            other_courses_count = sum(sub.courses_count for sub in other_subscriptions)

            # Get total assigned courses
            assigned_courses_count = CustomerCourse.objects.filter(user=user).count()

            # Calculate if any courses need to be unassigned
            # If other subscriptions can cover all assigned courses, no need to unassign
            if other_courses_count >= assigned_courses_count:
                return True, "Other subscriptions cover all assigned courses"

            # Calculate how many courses need to be unassigned
            to_unassign = min(
                courses_to_free,
                max(0, assigned_courses_count - other_courses_count)
            )

            if to_unassign <= 0:
                return True, "No courses need to be unassigned"

            # Get courses assigned to this subscription, ordered by assignment date (newest first)
            courses_to_unassign = CustomerCourse.objects.filter(
                subscription=subscription
            ).order_by('-assigned_at')[:to_unassign]

            # Unassign these courses
            unassigned_count = 0
            for course in courses_to_unassign:
                course.delete()
                unassigned_count += 1

            logger.info(f"Unassigned {unassigned_count} courses due to subscription {subscription_id} change")
            return True, f"Unassigned {unassigned_count} courses successfully"

        except UserSubscription.DoesNotExist:
            logger.error(f"Subscription {subscription_id} not found")
            return False, "Subscription not found"
        except Exception as e:
            logger.error(f"Error managing courses for subscription {subscription_id}: {str(e)}")
            return False, f"Error: {str(e)}"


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
