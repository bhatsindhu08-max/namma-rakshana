"""Google Cloud Application Default Credentials helpers."""


class GoogleCredentialsUnavailable(RuntimeError):
    """Raised when Google Cloud credentials are not configured or valid."""


def get_google_access_token() -> str:
    """Return an OAuth access token without exposing credential details."""
    try:
        import google.auth
        from google.auth.transport.requests import Request

        credentials, _ = google.auth.default(
            scopes=["https://www.googleapis.com/auth/cloud-platform"]
        )
        credentials.refresh(Request())
        if not credentials.token:
            raise GoogleCredentialsUnavailable("Google credentials returned no token")
        return credentials.token
    except GoogleCredentialsUnavailable:
        raise
    except Exception as error:
        raise GoogleCredentialsUnavailable(
            "Google Cloud credentials are unavailable"
        ) from error
