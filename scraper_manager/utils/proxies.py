"""The proxy URL a worker logs in with."""

from urllib.parse import quote


def login_url(server: str, username: str, password: str) -> str:
    """`http://user:pass@host:port`, login percent-encoded; the server alone without one."""
    if not username:
        return server
    login = quote(username, safe="")
    if password:
        login += ":" + quote(password, safe="")
    return server.replace("://", f"://{login}@", 1)
