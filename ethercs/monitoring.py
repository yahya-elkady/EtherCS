"""
Error reports to Sentry, only when SENTRY_DSN is set. Request data that can hold secrets is
removed first: cookies, headers, query strings, bodies and local variables.
"""


def scrub(event, _hint=None):
    request = event.get("request")
    if request:
        for field in ("cookies", "headers", "query_string", "data", "env"):
            request.pop(field, None)
        # the last part of a confirmation link is a secret
        if "/confirm-email/" in request.get("url", ""):
            request["url"] = request["url"].split("/confirm-email/")[0] + "/confirm-email/"
    return event


def init(dsn, environment):
    if not dsn:
        return False
    import sentry_sdk
    sentry_sdk.init(dsn=dsn, environment=environment, before_send=scrub, send_default_pii=False,
                    include_local_variables=False, max_request_body_size="never",
                    max_breadcrumbs=0, traces_sample_rate=0)
    return True
