class CyncError(Exception):
    """Cync error."""

class TwoFactorRequiredError(CyncError):
    """Two-factor required."""

class AuthFailedError(CyncError):
    """Auth failed."""

class RefreshFailedError(CyncError):
    """Token refresh failed for a transient reason (network error, timeout
    or server 5xx). The current token may still be valid, so the caller can
    retry later instead of forcing a full re-authentication."""

class NoHubConnectedError(CyncError):
    """No hub device is connected to Wi-Fi."""

class MissingAuthError(Exception):
    """Missing auth error."""

class BadRequestError(Exception):
    """For HTTP 400 Responses."""

class UnsupportedCapabilityError(Exception):
    """When a property that the device doesn't support is attempted to be accessed."""