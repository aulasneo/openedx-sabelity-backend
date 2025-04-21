"""
URLs for openedx_sabelity_backend.
"""
from django.urls import path, include
from rest_framework.routers import DefaultRouter
from openedx_sabelity_backend.views import CourseDeleteView
from openedx_sabelity_backend.views.inventory import CourseInventoryViewSet
from openedx_sabelity_backend.views.stripe import stripe_webhook_view
from openedx_sabelity_backend.views.subscriptions import SubscriptionViewSet

router = DefaultRouter()
router.register(r'course-inventory', CourseInventoryViewSet, basename='course-inventory')
router.register(r'course-subscription', SubscriptionViewSet, basename='course-subscription')



urlpatterns = [
    path(
        'courses/<str:course_key_string>/delete/',
        CourseDeleteView.as_view(),
        name='course-delete'
    ),
    path('webhook/', stripe_webhook_view, name='webhook'),
    path('', include(router.urls)),

]
