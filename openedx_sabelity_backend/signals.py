from django.dispatch import receiver

import logging
from cms.djangoapps.course_creators.models import send_admin_notification, CourseCreator
from django.db import transaction

logger = logging.getLogger(__name__)


for receiver_function in send_admin_notification._live_receivers(CourseCreator):
    if receiver_function.__module__ == 'cms.djangoapps.course_creators.admin':
        send_admin_notification.disconnect(receiver_function, sender=CourseCreator)
        logger.info("The original recipient of send_admin_notification has been disconnected.")



