import base64
import io

import pytest
from PIL import Image

from worker_shell import protocol
from worker_shell.app import make_job_handler
from worker_shell.connection import Outbox
from worker_shell.protocol import Job
from worker_shell.providers.base import ScrapeOutcome
from worker_shell.screenshots import to_jpeg


def encoded(image_format="PNG", size=(40, 30), mode="RGB") -> str:
    out = io.BytesIO()
    Image.new(mode, size, "white").save(out, image_format)
    return base64.b64encode(out.getvalue()).decode()


@pytest.mark.parametrize("mode", ["RGB", "RGBA", "P"])
def test_png_becomes_jpeg(mode):
    jpeg = Image.open(io.BytesIO(base64.b64decode(to_jpeg(encoded(mode=mode), 60))))
    assert (jpeg.format, jpeg.size) == ("JPEG", (40, 30))


def test_png_stays_when_it_cannot_convert():
    tall = encoded(size=(1, 65_536))
    broken = encoded()[:40]
    assert to_jpeg(tall, 60) == tall
    assert to_jpeg(broken, 60) == broken


def test_capture_error_image_is_dropped():
    assert to_jpeg(encoded("JPEG"), 60) is None
    assert to_jpeg(None, 60) is None


@pytest.mark.parametrize(("quality", "prefix"), [(None, "iVBORw0KGgo"), (60, "/9j/")])
async def test_job_quality_converts_the_screenshot(quality, prefix):
    class Client:
        async def run(self, job_type, url, options):
            return ScrapeOutcome(True, 200, {"screenshot": encoded(), "html": "x"}, None)

    outbox = Outbox()
    job = Job("a", "https://a.io", provider="crawl4ai", screenshot_quality=quality)
    await make_job_handler({"crawl4ai": Client()}, outbox)(job)
    data = protocol.decode(await outbox.peek())["data"]
    assert data["screenshot"].startswith(prefix)
    assert data["html"] == "x"


@pytest.mark.parametrize("quality", [0, 101, "80", True, 1.5])
def test_bad_quality_is_refused(quality):
    msg = {"type": "fetch", "version": protocol.PROTOCOL_VERSION, "provider": "crawl4ai"}
    with pytest.raises(protocol.ProtocolError):
        protocol.parse_job(
            {**msg, "job_id": "a", "url": "https://a.io", "screenshot_quality": quality}
        )
