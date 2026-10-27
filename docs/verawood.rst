Verawood compatibility
======================

Runtime and dependencies
------------------------

Use Python 3.12 and Django 5.2. Python 3.11 is no longer supported by this
plugin. The platform repository is now named ``openedx/openedx-platform``.
The compatibility baseline is its ``release/verawood`` branch, reviewed on
2026-10-26:

* `Platform Python requirement <https://github.com/openedx/openedx-platform/blob/release/verawood/pyproject.toml>`_
* `Platform dependency versions <https://github.com/openedx/openedx-platform/blob/release/verawood/requirements/edx/base.txt>`_

The shared runtime versions are Django 5.2.13, Django REST framework 3.17.1,
django-model-utils 5.0.0, edx-django-utils 8.0.1, edx-opaque-keys 4.0.0, and
openedx-atlas 0.7.0. These already matched the previous standalone lockfile;
the supported dependency ranges now explicitly target Verawood.
``requirements/verawood.txt`` freezes shared dependencies for standalone checks
and records the source blob. It also aligns PyMongo (4.4.0) and Click (8.3.3)
with the platform. Package metadata retains compatible version ranges.
Development tools now use the Python 3.12 baseline, including code-annotations 3.

Install the plugin package into the platform's existing environment. The
``requirements/*.txt`` files are standalone development/test locks, not a
replacement for the platform requirements. Run ``make upgrade`` under Python
3.12 to regenerate them, then run ``tox -e py312-django52,quality,pii_check,docs``.

Platform integration review
---------------------------

Verawood retains all three services used by this plugin:

* ``cms.djangoapps.contentstore.utils.delete_course(course_key, user_id,
  keep_instructors=False)``
* ``xmodule.modulestore.django.modulestore().get_course(course_key)``
* ``xmodule.contentstore.django.contentstore().delete_all_course_assets(course_key)``

The `Verawood deletion command <https://github.com/openedx/openedx-platform/blob/release/verawood/cms/djangoapps/contentstore/management/commands/delete_course.py>`_
uses the same lookup, deletion, and optional asset cleanup sequence. No service
import relocation or signature change is needed. Keeping the CMS helper also
retains the platform's bulk operations, deletion signals, and instructor cleanup.
Services remain lazily imported so standalone tests and LMS startup do not need
to load CMS dependencies.

The ``lms.djangoapp`` and ``cms.djangoapp`` entry points remain supported.
Settings are registered for both services; the deletion URL is registered only
in CMS at ``/api/v1/courses/<course_key>/delete/``. The existing GET interface
and query flags ``keep_instructors`` and ``remove_assets`` are unchanged.

Deployment verification
-----------------------

The standalone tests mock platform services; they do not run MongoDB, platform
signals, or the complete CMS environment. Before production deployment:

#. Install the plugin in a Verawood staging image and run ``pip check``.
#. Run both LMS and CMS Django system checks and confirm the plugin loads.
#. With a disposable course and authenticated account, exercise the CMS endpoint
   using the default flags, then repeat with a newly created disposable course
   and ``keep_instructors=true&remove_assets=true``.
#. Confirm course removal, instructor retention/removal, asset cleanup, and
   platform signal side effects. Verify malformed and unknown course IDs and
   anonymous requests are rejected.
