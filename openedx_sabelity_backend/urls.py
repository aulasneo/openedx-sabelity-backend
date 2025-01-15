"""
URLs for openedx_sabelity_backend.
"""
from django.urls import path

from openedx_sabelity_backend.views import CourseDeleteView

urlpatterns = [
    path(
        'courses/<str:course_key_string>/delete/',
        CourseDeleteView.as_view(),
        name='course-delete'
    ),
]
