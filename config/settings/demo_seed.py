"""Dev only: settings for the one-off seed job (Cloud Run job care-dev-seed), never for the service.

Upstream's fixture loader refuses to run unless DEBUG is on and IS_PRODUCTION is off; the demo service runs
production settings, so the seed job alone switches both. See sraisth ADR 0012.
"""

from .demo import *  # noqa: F403

DEBUG = True
IS_PRODUCTION = False
# The fixture loader calls the API in-process (Django test client: plain http)
SECURE_SSL_REDIRECT = False
