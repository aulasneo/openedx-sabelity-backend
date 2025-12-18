"""
URLs for openedx_sabelity_backend.
"""
from django.urls import path, include
from django.contrib import admin
from rest_framework.routers import DefaultRouter
from openedx_sabelity_backend.views import CourseDeleteView
from openedx_sabelity_backend.views.inventory import CourseInventoryViewSet
from openedx_sabelity_backend.views.stripe import stripe_webhook_view
from openedx_sabelity_backend.views.subscriptions import SubscriptionViewSet

router = DefaultRouter()
router.register(r'course-inventory', CourseInventoryViewSet, basename='course-inventory')
router.register(r'course-subscription', SubscriptionViewSet, basename='course-subscription')



urlpatterns = [
    path('admin/', admin.site.urls),
    path(
        '<str:course_key_string>/delete/',
        CourseInventoryViewSet.as_view({'get': 'delete_course'}),
        name='delete_course'
    ),
    path(
        '<str:subscription_id>/get_user_subscription/',
        SubscriptionViewSet.as_view({'get': 'get_user_subscription'}),
        name='get_user_subscription'
    ),

    path('webhook/', stripe_webhook_view, name='webhook'),
    path('', include(router.urls)),

]
