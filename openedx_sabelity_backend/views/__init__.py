from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
from rest_framework.permissions import IsAuthenticated


class CourseDeleteView(APIView):
    """
    API view for deleting a course.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request, course_key_string):
        from cms.djangoapps.contentstore.utils import delete_course  # pylint: disable=import-error
        from opaque_keys import InvalidKeyError
        from opaque_keys.edx.keys import CourseKey
        from xmodule.contentstore.django import contentstore
        from xmodule.modulestore.django import modulestore

        try:
            course_key = CourseKey.from_string(course_key_string)

            course = modulestore().get_course(course_key)
            if not course:
                return Response(
                    {'error': f'Course not found: {course_key_string}'},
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
