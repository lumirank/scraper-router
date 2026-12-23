"""Crawl jobs: store a started crawl, then poll or cancel it where it runs."""

import uuid

from sqlalchemy.orm import Session

from core.enums import CrawlState, Provider, ServedBy
from core.errors import INVALID_KEY, ErrorCode, Failure
from db import ApiKey, Crawl
from providers.firecrawl.fields import read_crawl_status
from repos import create_crawl_job, get_client_crawl_job, set_crawl_job_status
from services.call_runner import Finish, self_hosted_instance
from services.firecrawl_runner import call_job


def start_finisher(db: Session, api_key: ApiKey) -> Finish:
    """Stores the crawl a start created, and returns our job id for the reply."""

    def start_job(data: dict, served_by: str, firecrawl_key_id) -> dict:
        job = create_crawl_job(
            db, api_key.id, data["firecrawl_job_id"], served_by, firecrawl_key_id
        )
        return {"job_id": str(job.id), "status": job.status}

    return start_job


def poll(
    db: Session, api_key: ApiKey | None, job_id: uuid.UUID, skip: int | None
) -> dict | Failure:
    """The crawl's progress and pages; saves its last status."""
    job = _client_job(db, api_key, job_id)
    if isinstance(job, Failure):
        return job
    params = {"skip": skip} if skip else None
    outcome = call_job(db, job, "GET", params, read_crawl_status)
    if isinstance(outcome, Failure):
        return outcome
    set_crawl_job_status(db, job, outcome["status"])
    return _reply(job, {"job_id": str(job.id), **outcome})


def cancel(db: Session, api_key: ApiKey | None, job_id: uuid.UUID) -> dict | Failure:
    """Stop the crawl on the Firecrawl that runs it."""
    job = _client_job(db, api_key, job_id)
    if isinstance(job, Failure):
        return job
    outcome = call_job(db, job, "DELETE", None, lambda reply: {})
    if isinstance(outcome, Failure):
        return outcome
    set_crawl_job_status(db, job, CrawlState.CANCELLED)
    return _reply(job, {"job_id": str(job.id), "status": CrawlState.CANCELLED.value})


def _client_job(
    db: Session, api_key: ApiKey | None, job_id: uuid.UUID
) -> Crawl | Failure:
    """The crawl this client key started, else the failure to send."""
    if api_key is None:
        return INVALID_KEY
    job = get_client_crawl_job(db, job_id, api_key.id)
    if job is None:
        return Failure(
            404, ErrorCode.JOB_NOT_FOUND, "No crawl with this id for this key"
        )
    return job


def _reply(job: Crawl, data: dict) -> dict:
    """A poll or cancel reply: the provider and instance that run the crawl."""
    if job.served_by == ServedBy.SELF_HOSTED:
        provider, instance = Provider.FIRECRAWL, self_hosted_instance()
    else:
        provider = Provider.FIRECRAWL_CLOUD
        instance = str(job.firecrawl_key_id) if job.firecrawl_key_id else None
    return {
        "success": True,
        "provider": provider.value,
        "served_by": job.served_by,
        "served_by_instance_id": instance,
        "data": data,
    }
