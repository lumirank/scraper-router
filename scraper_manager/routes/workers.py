"""Worker routes; admin session required."""

import uuid

from fastapi import APIRouter, status

from controllers import workers
from core.deps import CurrentUser, DbSession
from routes.responses import errors
from schemas import WorkerJobOut, WorkerJobSend, WorkerOut, WorkerUpdate

router = APIRouter()


@router.get(
    "/admin/workers",
    response_model=list[WorkerOut],
    tags=["Workers"],
    responses=errors(401),
)
def admin_list_workers(db: DbSession, user: CurrentUser):
    """List workers.

    Every worker that ever sent a hello, online first, with its job counts
    and live state."""
    return workers.list_all(db)


@router.patch(
    "/admin/workers/{worker_id}",
    response_model=WorkerOut,
    tags=["Workers"],
    responses=errors(401, 404, texts={404: "No worker or proxy with this id."}),
)
def admin_update_worker(
    worker_id: uuid.UUID, body: WorkerUpdate, db: DbSession, user: CurrentUser
):
    """Update a worker.

    Changes only the fields sent. A disabled worker gets no new jobs; running
    jobs finish. A new `proxy_id` applies in the background, or on the next
    connect of an offline worker; `proxy.state` shows how it goes, and sending
    the same `proxy_id` tries again. Both survive reconnects and restarts."""
    return workers.update(db, worker_id, body)


@router.get(
    "/admin/worker-jobs",
    response_model=list[WorkerJobOut],
    tags=["Workers"],
    responses=errors(401),
)
def admin_list_worker_jobs(user: CurrentUser):
    """List worker jobs.

    Requests running on a worker, then requests waiting in the queue, oldest
    first. Finished requests are in List calls."""
    return workers.list_jobs()


@router.post(
    "/admin/worker-jobs/{worker_job_id}/cancel",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["Workers"],
    responses=errors(401, 404, texts={404: "No queued job with this id."}),
)
def admin_cancel_worker_job(worker_job_id: str, user: CurrentUser):
    """Cancel a queued job.

    The client gets 503 with code `job_cancelled`. A running job cannot be
    cancelled."""
    workers.cancel_job(worker_job_id)


@router.post(
    "/admin/worker-jobs/{worker_job_id}/send-to-worker",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["Workers"],
    responses=errors(
        401,
        404,
        texts={404: "No queued job with this id, or the worker can't take it."},
    ),
)
def admin_send_worker_job_to_worker(
    worker_job_id: str, body: WorkerJobSend, user: CurrentUser
):
    """Send a queued job to a worker.

    The job runs on this worker at its next free slot.
    If the worker goes offline, disabled, or unhealthy, normal routing resumes."""
    workers.send_job_to_worker(worker_job_id, body.worker_id)


@router.post(
    "/admin/worker-jobs/{worker_job_id}/send-to-cloud",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["Workers"],
    responses=errors(401, 404, texts={404: "No queued job with this id."}),
)
def admin_send_worker_job_to_cloud(worker_job_id: str, user: CurrentUser):
    """Send a queued job to the cloud.

    The job leaves the worker queue now. A `firecrawl` job goes on to the
    self-hosted Firecrawl when it is set; then, as on a failure, the call moves to
    the next listed provider, such as `firecrawl_cloud`."""
    workers.send_job_to_cloud(worker_job_id)
