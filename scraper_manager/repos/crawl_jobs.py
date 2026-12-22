import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from db.models import Crawl


def create_crawl_job(
    session: Session,
    api_key_id: uuid.UUID,
    firecrawl_job_id: str,
    served_by: str,
    firecrawl_key_id: uuid.UUID | None,
) -> Crawl:
    """Store a started crawl, so its polls reach the Firecrawl that runs it."""
    job = Crawl(
        api_key_id=api_key_id,
        firecrawl_job_id=firecrawl_job_id,
        served_by=served_by,
        firecrawl_key_id=firecrawl_key_id,
    )
    session.add(job)
    session.commit()
    return job


def get_client_crawl_job(
    session: Session, job_id: uuid.UUID, api_key_id: uuid.UUID
) -> Crawl | None:
    """The crawl with this id that this client key started; None for any other."""
    return session.scalar(
        select(Crawl).where(Crawl.id == job_id, Crawl.api_key_id == api_key_id)
    )


def set_crawl_job_status(session: Session, job: Crawl, status: str):
    """Save the status the last poll saw."""
    job.status = status[:16]
    session.commit()
