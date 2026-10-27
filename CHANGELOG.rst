Change Log
##########

..
   All enhancements and patches to openedx_sabelity_backend will be documented
   in this file.  It adheres to the structure of https://keepachangelog.com/ ,
   but in reStructuredText instead of Markdown (for ease of incorporation into
   Sphinx documentation and the PyPI description).

   This project adheres to Semantic Versioning (https://semver.org/).

.. There should always be an "Unreleased" section for changes pending release.

Unreleased
**********

* Target Open edX Verawood with Python 3.12 and Django 5.2.
* Align dependencies with Verawood and regenerate dependency locks.
* Replace the stale Django 4.2 CI target with Python 3.12 / Django 5.2.
* Verify the retained CMS course-deletion service contract and add regression
  coverage for deletion options, missing courses, authentication, and failures.

0.1.0 – 2025-01-03
**********************************************

Added
=====

* First release on PyPI.
