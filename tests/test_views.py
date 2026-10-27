"""Tests for API views."""

from types import SimpleNamespace
from unittest.mock import Mock

from opaque_keys.edx.keys import CourseKey
from rest_framework.test import APIRequestFactory, force_authenticate

from openedx_sabelity_backend.views import CourseDeleteView, _get_openedx_course_services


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
    course_key = CourseKey.from_string("course-v1:edX+DemoX+2024")
    modulestore.return_value.get_course.assert_called_once_with(course_key)
    delete_course.assert_called_once_with(course_key, 7, True)
    contentstore.return_value.delete_all_course_assets.assert_called_once_with(course_key)


def test_course_delete_defaults_preserve_assets(monkeypatch):
    """Default options remove instructors and leave course assets intact."""
    delete_course, contentstore, modulestore = Mock(), Mock(), Mock()
    monkeypatch.setattr(
        "openedx_sabelity_backend.views._get_openedx_course_services",
        Mock(return_value=(delete_course, contentstore, modulestore)),
    )
    course_id = "course-v1:edX+DemoX+2024"

    response = CourseDeleteView.as_view()(_build_request("/"), course_id)

    assert response.status_code == 200
    course_key = CourseKey.from_string(course_id)
    modulestore.return_value.get_course.assert_called_once_with(course_key)
    delete_course.assert_called_once_with(course_key, 7, False)
    contentstore.assert_not_called()


def test_course_delete_missing_course(monkeypatch):
    """A missing course must not trigger deletion or asset cleanup."""
    delete_course, contentstore, modulestore = Mock(), Mock(), Mock()
    modulestore.return_value.get_course.return_value = None
    monkeypatch.setattr(
        "openedx_sabelity_backend.views._get_openedx_course_services",
        Mock(return_value=(delete_course, contentstore, modulestore)),
    )

    response = CourseDeleteView.as_view()(_build_request("/"), "course-v1:edX+DemoX+2024")

    assert response.status_code == 404
    delete_course.assert_not_called()
    contentstore.assert_not_called()


def test_course_delete_requires_authentication(monkeypatch):
    """Anonymous requests must not access platform services."""
    services = Mock()
    monkeypatch.setattr("openedx_sabelity_backend.views._get_openedx_course_services", services)

    response = CourseDeleteView.as_view()(APIRequestFactory().get("/"), "course-v1:edX+DemoX+2024")

    assert response.status_code in (401, 403)
    services.assert_not_called()


def test_course_delete_failure_preserves_assets(monkeypatch):
    """A failed platform deletion must not proceed to asset deletion."""
    delete_course, contentstore, modulestore = Mock(), Mock(), Mock()
    delete_course.side_effect = RuntimeError("Deletion failed")
    monkeypatch.setattr(
        "openedx_sabelity_backend.views._get_openedx_course_services",
        Mock(return_value=(delete_course, contentstore, modulestore)),
    )

    response = CourseDeleteView.as_view()(
        _build_request("/?remove_assets=true"), "course-v1:edX+DemoX+2024",
    )

    assert response.status_code == 500
    contentstore.assert_not_called()


def test_verawood_service_imports(monkeypatch):
    """Resolve the CMS and xmodule entry points retained in Verawood."""
    modules = {
        "cms.djangoapps.contentstore.utils": SimpleNamespace(delete_course=Mock()),
        "xmodule.contentstore.django": SimpleNamespace(contentstore=Mock()),
        "xmodule.modulestore.django": SimpleNamespace(modulestore=Mock()),
    }
    monkeypatch.setattr("openedx_sabelity_backend.views.import_module", modules.__getitem__)

    assert _get_openedx_course_services() == (
        modules["cms.djangoapps.contentstore.utils"].delete_course,
        modules["xmodule.contentstore.django"].contentstore,
        modules["xmodule.modulestore.django"].modulestore,
    )
