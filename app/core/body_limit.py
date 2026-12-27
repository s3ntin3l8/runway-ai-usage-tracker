"""Request body limits.

FastAPI reads a JSON body before it resolves dependencies, so an auth check
cannot stop an anonymous caller from making the server buffer one. The cap has
to be enforced on the receive channel, by ``FastAPI(max_body_size=...)``.
"""

import sys

# Application-wide cap on a request body.
MAX_REQUEST_BODY_BYTES = 8 * 1024 * 1024

# Route override for the ``validate_ingest_auth`` routes ONLY. They declare no
# body parameter, so nothing is read before the HMAC pre-flight, which enforces
# MAX_REQUEST_BODY_BYTES itself with its own 401-before-413 order and error body.
# The framework's cap would replace both with a plain-text 413. Never use this on
# a route with a body parameter: it would be read without any limit.
SELF_CAPPED_BODY = sys.maxsize
