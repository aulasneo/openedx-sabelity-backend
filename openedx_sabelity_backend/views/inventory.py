from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated, AllowAny
from rest_framework.response import Response

from openedx_sabelity_backend.utils import CourseInventoryFactory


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
        self.inventory_service = CourseInventoryFactory()

    @action(detail=False, methods=['get'])
    def available_courses(self, request):
        """
        Get the number of available course slots for the current user.
        """
        available_count = self.inventory_service.get_available_courses_count(request.user.id)

        return Response({
            'available_courses': available_count
        })

    @action(detail=False, methods=['get'])
    def inventory(self, request):
        """
        Get detailed inventory information for the current user.
        """
        inventory = self.inventory_service.get_subscription_inventory(request.user.id)

        return Response(inventory)

    @action(detail=False, methods=['post'])
    def assign(self, request):
        """
        Assign a course to the current user.

        Request body should contain:
        {
            "course_id": "course-v1:edX+DemoX+Demo_Course"
        }
        """
        course_id = request.data.get('course_id')
        if not course_id:
            return Response(
                {'error': 'course_id is required'},
                status=status.HTTP_400_BAD_REQUEST
            )

        success, message = self.inventory_service.assign_course(request.user.id, course_id)

        if success:
            return Response({'message': message})
        else:
            return Response({'error': message}, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=False, methods=['post'])
    def unassign(self, request):
        """
        Unassign a course from the current user.

        Request body should contain:
        {
            "course_id": "course-v1:edX+DemoX+Demo_Course"
        }
        """
        course_id = request.data.get('course_id')
        if not course_id:
            return Response(
                {'error': 'course_id is required'},
                status=status.HTTP_400_BAD_REQUEST
            )

        success, message = self.inventory_service.unassign_course(request.user.id, course_id)

        if success:
            return Response({'message': message})
        else:
            return Response({'error': message}, status=status.HTTP_400_BAD_REQUEST)
