from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated, AllowAny
from rest_framework.response import Response
from openedx_sabelity_backend.base_interfaces import logger
from openedx_sabelity_backend.models import StripeCustomer, Product
from openedx_sabelity_backend.stripe.services.subscription import SubscriptionService


class CourseInventoryViewSet(viewsets.ViewSet):
    """
    ViewSet for managing course inventory and subscriptions.

    Provides endpoints to:
    - Get available course count
    - Get detailed subscription inventory
    - Assign courses to users
    - Unassign courses from users
    """
    permission_classes = [AllowAny]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)


    @action(detail=False, methods=['get'])
    def inventory(self, request):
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

            from common.djangoapps.student.roles import (CourseInstructorRole, UserBasedRole)
            instructor_courses = UserBasedRole(request.user, CourseInstructorRole.ROLE).courses_with_role().count()

            # Initialize subscription service
            subscription_service = SubscriptionService()

            # Get customer for current user
            customer_id = StripeCustomer.objects.get(user=request.user).stripe_customer_id

            # Get active subscriptions for this customer
            subscriptions = subscription_service.list_customer_subscriptions(
                customer_id=customer_id,
                status='active',
                limit=1  # Assuming one active subscription per user
            )

            # Check if there are any active subscriptions
            if not subscriptions.data:
                return Response(
                    {'detail': 'No active subscription found for this user'},
                    status=status.HTTP_404_NOT_FOUND
                )

            # Get the subscription details
            subscription = subscriptions.data[0]
            subscription_id = subscription.id

            # Get more detailed information about the subscription
            subscription_details = subscription_service.retrieve_subscription(subscription_id)

            # Get plan information
            items = subscription_details['items']['data']

            total_courses = 0
            for item in items:
                try:
                    product = Product.objects.get(stripe_id=item.price.product)
                    total_courses = product.courses_count + total_courses
                except Product.DoesNotExist:
                    logger.error(f"Error getting product {item.price.product}")
                    return Response(status=500)

            # Calculate totals
            available_courses = max(0, total_courses - instructor_courses)

            inventory = {
                'total_courses': total_courses,
                'assigned_courses_count': instructor_courses,
                'available_courses': available_courses,
            }

        except Exception as e:
            logger.error(f" for user {request.user.username}: {str(e)}")
            inventory = {
                'error': str(e),
                'total_courses': 0,
                'assigned_courses_count': 0,
                'available_courses': 0,
            }

        return Response(inventory)

    @action(detail=True, methods=['get'], url_path="delete")
    def delete_course(self, request, **kwargs):
        """
        Unassign a course from the current user.

        Request body should contain:
        {
            "course_id": "course-v1:edX+DemoX+Demo_Course"
        }
        """
        from cms.djangoapps.contentstore.utils import delete_course  # pylint: disable=import-error
        from opaque_keys import InvalidKeyError
        from opaque_keys.edx.keys import CourseKey
        from xmodule.contentstore.django import contentstore
        from xmodule.modulestore.django import modulestore
        course_key_string = kwargs.get('pk')
        try:
            course_key = CourseKey.from_string(course_key_string)

            course = modulestore().get_course(course_key)
            if not course:
                return Response(
                    {'error': f'Course not found: {kwargs.get("pk")}'},
                    status=status.HTTP_404_NOT_FOUND
                )

            keep_instructors = request.query_params.get('keep_instructors', 'false').lower() == 'true'
            remove_assets = request.query_params.get('remove_assets', 'false').lower() == 'true'

            delete_course(course_key, request.user.id, keep_instructors)

            if remove_assets:
                contentstore().delete_all_course_assets(course_key)

            return Response({
                'message': f'Course {course_key_string} deleted successfully',
            }, status=status.HTTP_200_OK)

        except InvalidKeyError:
            return Response(
                {'error': f'Invalid course key format: {course_key_string}'},
                status=status.HTTP_400_BAD_REQUEST
            )
        except Exception as e:
            return Response(
                {'error': f'Failed to delete course: {str(e)}'},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )
