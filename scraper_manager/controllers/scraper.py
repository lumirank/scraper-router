"""Scraper routes: run the request, then send our reply or error shape."""

import uuid

from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from core.enums import Operation
from core.errors import Failure, error_response
from db import ApiKey
from schemas import CrawlRequest, MapRequest, ScrapeRequest, SearchRequest
from services import crawl_jobs
from services.call_runner import Reply, run_request


def scrape(db: Session, api_key: ApiKey | None, body: ScrapeRequest) -> JSONResponse:
    return _respond(run_request(db, api_key, Operation.SCRAPE, body))


def map_site(db: Session, api_key: ApiKey | None, body: MapRequest) -> JSONResponse:
    return _respond(run_request(db, api_key, Operation.MAP, body))


def search(db: Session, api_key: ApiKey | None, body: SearchRequest) -> JSONResponse:
    return _respond(run_request(db, api_key, Operation.SEARCH, body))


def crawl(db: Session, api_key: ApiKey | None, body: CrawlRequest) -> JSONResponse:
    finish = crawl_jobs.start_finisher(db, api_key) if api_key else None
    return _respond(run_request(db, api_key, Operation.CRAWL, body, finish))


def crawl_status(
    db: Session, api_key: ApiKey | None, job_id: uuid.UUID, skip: int | None
) -> dict | JSONResponse:
    return _result(crawl_jobs.poll(db, api_key, job_id, skip))


def cancel_crawl(
    db: Session, api_key: ApiKey | None, job_id: uuid.UUID
) -> dict | JSONResponse:
    return _result(crawl_jobs.cancel(db, api_key, job_id))


def _respond(reply: Reply) -> JSONResponse:
    if reply.failure is not None:
        return error_response(reply.failure, reply.content)
    return JSONResponse(reply.content)


def _result(outcome: dict | Failure) -> dict | JSONResponse:
    if isinstance(outcome, Failure):
        return error_response(outcome)
    return outcome
