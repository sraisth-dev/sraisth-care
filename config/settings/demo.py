"""Zero-cost demo deployment (Cloud Run, scale to zero). Fictional demo data only, never real patients.

Redis runs inside the container (scripts/start-demo.sh); Celery tasks run in the request.
"""

from .production import *  # noqa

CELERY_TASK_ALWAYS_EAGER = True  # no worker or beat container in the demo
USE_SMS = False
