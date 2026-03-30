"""Tests for API views."""

from types import SimpleNamespace
from unittest.mock import Mock

from rest_framework.test import APIRequestFactory, force_authenticate

from openedx_sabelity_backend.views import CourseDeleteView


def _build_request(path):
    """Create an authenticated request for the view."""
    request = APIRequestFactory().get(path)
    user = SimpleNamespace(id=7, is_authenticated=True)
    force_authenticate(request, user=user)
    return request


def test_course_delete_returns_service_unavailable_without_openedx_platform(monkeypatch):
    """The view should degrade cleanly when edx-platform services are unavailable."""
    monkeypatch.setattr(
        "openedx_sabelity_backend.views._get_openedx_course_services",
        Mock(side_effect=ModuleNotFoundError("cms")),
    )

    response = CourseDeleteView.as_view()(_build_request("/api/v1/courses/test/delete/"), "course-v1:test")

    assert response.status_code == 503
    assert response.data["error"] == "Open edX CMS dependencies are not available in this environment."


def test_course_delete_returns_bad_request_for_invalid_course_keys(monkeypatch):
    """Invalid course keys should be rejected before any service calls run."""
    service_factory = Mock()
    monkeypatch.setattr(
        "openedx_sabelity_backend.views._get_openedx_course_services",
        Mock(return_value=(service_factory, service_factory, service_factory)),
    )

    response = CourseDeleteView.as_view()(_build_request("/api/v1/courses/test/delete/"), "bad-key")

    assert response.status_code == 400
    assert "Invalid course key format" in response.data["error"]


def test_course_delete_uses_openedx_services(monkeypatch):
    """A valid request should call the modulestore, delete helper, and contentstore."""
    delete_course = Mock()
    contentstore = Mock()
    modulestore = Mock()
    modulestore.return_value.get_course.return_value = SimpleNamespace(id="course")
    monkeypatch.setattr(
        "openedx_sabelity_backend.views._get_openedx_course_services",
        Mock(return_value=(delete_course, contentstore, modulestore)),
    )

    response = CourseDeleteView.as_view()(
        _build_request(
            "/api/v1/courses/course-v1:edX+DemoX+2024/delete/?keep_instructors=true&remove_assets=true"
        ),
        "course-v1:edX+DemoX+2024",
    )

    assert response.status_code == 200
    delete_course.assert_called_once()
    contentstore.return_value.delete_all_course_assets.assert_called_once()
