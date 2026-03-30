"""API views for openedx_sabelity_backend."""

import logging
from importlib import import_module

from opaque_keys import InvalidKeyError
from opaque_keys.edx.keys import CourseKey
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

logger = logging.getLogger(__name__)


def _get_openedx_course_services():
    """
    Import Open edX course services only when the view is used.

    This keeps the plugin importable in standalone environments, while still
    using the standard CMS services inside edx-platform.
    """
    delete_course = import_module("cms.djangoapps.contentstore.utils").delete_course
    contentstore = import_module("xmodule.contentstore.django").contentstore
    modulestore = import_module("xmodule.modulestore.django").modulestore
    return delete_course, contentstore, modulestore


class CourseDeleteView(APIView):
    """
    API view for deleting a course.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request, course_key_string):
        """
        Delete a course and optionally remove its assets.
        """
        try:
            delete_course, contentstore_factory, modulestore_factory = _get_openedx_course_services()
        except ModuleNotFoundError:
            return Response(
                {'error': 'Open edX CMS dependencies are not available in this environment.'},
                status=status.HTTP_503_SERVICE_UNAVAILABLE
            )

        try:
            course_key = CourseKey.from_string(course_key_string)

            course = modulestore_factory().get_course(course_key)
            if not course:
                return Response(
                    {'error': f'Course not found: {course_key_string}'},
                    status=status.HTTP_404_NOT_FOUND
                )

            keep_instructors = request.query_params.get('keep_instructors', 'false').lower() == 'true'
            remove_assets = request.query_params.get('remove_assets', 'false').lower() == 'true'

            delete_course(course_key, request.user.id, keep_instructors)

            if remove_assets:
                contentstore_factory().delete_all_course_assets(course_key)

            return Response({
                'message': f'Course {course_key_string} deleted successfully',
            }, status=status.HTTP_200_OK)

        except InvalidKeyError:
            return Response(
                {'error': f'Invalid course key format: {course_key_string}'},
                status=status.HTTP_400_BAD_REQUEST
            )
        except Exception as exc:  # pylint: disable=broad-exception-caught
            logger.exception("Failed to delete course %s", course_key_string)
            return Response(
                {'error': f'Failed to delete course: {exc}'},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )
