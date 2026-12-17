import asyncio

from worker_shell.protocol import Job
from worker_shell.queue_service import EnqueueResult, QueueService


def job(i: int) -> Job:
    return Job(job_id=f"j{i}", url=f"https://example.com/{i}")


async def test_runs_jobs_in_order_with_single_consumer():
    seen: list[str] = []

    async def handler(j: Job) -> None:
        seen.append(j.job_id)

    q = QueueService(handler, capacity=10, concurrency=1)
    for i in range(3):
        assert q.enqueue(job(i)) is EnqueueResult.ACCEPTED
    q.start()
    await asyncio.wait_for(q.join(), 1)
    await q.stop()
    assert seen == ["j0", "j1", "j2"]


async def test_rejects_when_full_and_duplicate():
    async def handler(j: Job) -> None:
        pass

    q = QueueService(handler, capacity=1, concurrency=1)
    assert q.enqueue(job(0)) is EnqueueResult.ACCEPTED
    assert q.enqueue(job(0)) is EnqueueResult.DUPLICATE
    assert q.enqueue(job(1)) is EnqueueResult.QUEUE_FULL


async def test_limits_concurrency_and_survives_handler_error():
    active = 0
    peak = 0
    gate = asyncio.Event()

    async def handler(j: Job) -> None:
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await gate.wait()
        active -= 1
        if j.job_id == "j0":
            raise RuntimeError("boom")

    q = QueueService(handler, capacity=10, concurrency=2)
    for i in range(5):
        q.enqueue(job(i))
    q.start()
    await asyncio.sleep(0.05)
    assert q.running == 2
    gate.set()
    await asyncio.wait_for(q.join(), 1)
    await q.stop()
    assert peak == 2
    # Finished ids free up for redelivery.
    assert q.enqueue(job(0)) is EnqueueResult.ACCEPTED
