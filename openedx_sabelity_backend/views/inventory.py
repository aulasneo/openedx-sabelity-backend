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
    permission_classes = [IsAuthenticated]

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
            print("====> ", instructor_courses)
            # Initialize subscription service
            subscription_service = SubscriptionService()
    
            # Get customer for current user
            customer_id = StripeCustomer.objects.get(user=request.user).stripe_customer_id
            print("====> CUSTOMER", instructor_courses)
    
    
            # Get active subscriptions for this customer (all of them)
            subscriptions = subscription_service.list_customer_subscriptions(
                customer_id=customer_id,
                status='active',
            )
            print("====> LIST CUS SUBS", subscriptions)


            # Check if there are any active subscriptions
            if not subscriptions.data:
                return Response(
                    {'detail': 'No active subscription found for this user'},
                    status=status.HTTP_404_NOT_FOUND
                )
            # Aggregate course counts from all active subscriptions
            total_courses = 0
            for subscription in subscriptions.data:
                subscription_id = subscription.id

                # Get more detailed information about each subscription
                subscription_details = subscription_service.retrieve_subscription(subscription_id)

                # Get plan information
                items = subscription_details['items']['data']
                print("====> ITEMS FOR SUB", subscription_id, items)

                for item in items:
                    try:
                        product = Product.objects.get(stripe_id=item.price.product)
                        # Tener en cuenta la cantidad de cada item de suscripción.
                        item_quantity = getattr(item, 'quantity', 1) or 1
                        total_courses += product.courses_count * item_quantity
                    except Product.DoesNotExist:
                        logger.error(f"Error getting product {item.price.product}")
    
            # Calculate totals
            available_courses = max(0, total_courses - instructor_courses)
            print("====> ITEMS", total_courses)
    
            inventory = {
                'total_courses': total_courses,
                'assigned_courses_count': instructor_courses,
                'available_courses': available_courses,
            }
    
        except Exception as e:
            logger.error(f"Error getting inventory for user {request.user.username}: {str(e)}")
            inventory = {
                'error': str(e),
                'total_courses': 0,
                'assigned_courses_count': 0,
                'available_courses': 0,
            }
    
        return Response(inventory)