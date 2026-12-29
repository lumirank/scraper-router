"""Poll and cancel crawls on the Firecrawl that runs them."""

from collections.abc import Callable

from sqlalchemy.orm import Session

from core.enums import ServedBy
from core.errors import ErrorCode, Failure
from db import Crawl
from providers.firecrawl import client as firecrawl_client
from providers.firecrawl.client import call_firecrawl, call_self_hosted
from providers.http import ProviderRequestError
from repos import get_provider_key
from services.pool_runner import read_reply


def call_job(
    db: Session,
    job: Crawl,
    method: str,
    params: dict | None,
    read: Callable[[dict], dict | None],
) -> dict | Failure:
    """Call the Firecrawl that runs this crawl, with the key that started it."""
    path = f"crawl/{job.firecrawl_job_id}"
    try:
        if job.served_by == ServedBy.SELF_HOSTED:
            if not firecrawl_client.SELF_HOSTED_FIRECRAWL_URL:
                return Failure(
                    502,
                    ErrorCode.PROVIDER_UNREACHABLE,
                    "SELF_HOSTED_FIRECRAWL_URL is not set",
                )
            reply = call_self_hosted(method, path, params)
        else:
            pool_key = (
                get_provider_key(db, job.provider_key_id)
                if job.provider_key_id
                else None
            )
            if pool_key is None:
                return Failure(
                    502,
                    ErrorCode.JOB_KEY_GONE,
                    "The pool key that started this crawl is gone",
                )
            reply = call_firecrawl(method, path, pool_key.api_key, params)
    except ProviderRequestError as e:
        return Failure(502, ErrorCode.PROVIDER_UNREACHABLE, str(e))
    if reply.status_code == 404:
        return Failure(
            404, ErrorCode.JOB_NOT_FOUND, "Firecrawl has no crawl with this id"
        )
    return read_reply("Firecrawl", reply, read)
