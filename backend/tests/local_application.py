"""Business regression tests isolate route behavior from authentication."""
from sellerpilot.main import create_app as secure_create_app


def create_app(settings):
    return secure_create_app(settings, security_guard=lambda request: None)
