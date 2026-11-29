import asyncio
import threading
import time

import httpx
from fastapi.testclient import TestClient

from .main import HTML, app

client = TestClient(app)

def test_default_file_name():
    response = client.post(
        "/pdfs",
        json={"html": "<h1>Hello World</h1>"},
    )

    assert response.status_code == 200
    assert response.headers['content-disposition'] == 'attachment; name="weasyprint"; filename="weasyprint.pdf"'
    assert response.headers['content-type'] == 'application/pdf'

def test_empty_file_name():
    response = client.post(
        "/pdfs",
        json={"filename": "           ", "html": "<h1>Hello World</h1>"},
    )

    assert response.status_code == 200
    assert response.headers['content-disposition'] == 'attachment; name="weasyprint"; filename="weasyprint.pdf"'
    assert response.headers['content-type'] == 'application/pdf'

def test_strip_specific_file_name():
    response = client.post(
        "/pdfs",
        json={"filename": "   shipping-label   ", "html": "<h1>Hello World</h1>"},
    )

    assert response.status_code == 200
    assert response.headers['content-disposition'] == 'attachment; name="shipping-label"; filename="shipping-label.pdf"'
    assert response.headers['content-type'] == 'application/pdf'

def test_concurrent_requests():
    async def run():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as async_client:
            return await asyncio.gather(
                *(
                    async_client.post("/pdfs", json={"html": "<h1>Hello World</h1>"})
                    for _ in range(8)
                )
            )

    responses = asyncio.run(run())

    for response in responses:
        assert response.status_code == 200
        assert response.headers['content-type'] == 'application/pdf'
        assert response.content.startswith(b'%PDF')

def test_render_does_not_block_event_loop(monkeypatch):
    started = threading.Event()
    release = threading.Event()

    def fake_write_pdf(self, *args, **kwargs):
        started.set()
        assert release.wait(timeout=5.0), "timed out waiting for release event"
        return b"%PDF-1.4\n"

    monkeypatch.setattr(HTML, "write_pdf", fake_write_pdf)

    async def run():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as async_client:
            pdf_task = asyncio.create_task(
                async_client.post("/pdfs", json={"html": "<h1>Hello World</h1>"})
            )
            try:
                assert await asyncio.to_thread(started.wait, 5.0), "render did not start in time"
                openapi_response = await async_client.get("/openapi.json")
                assert openapi_response.status_code == 200
                assert not pdf_task.done()
            finally:
                release.set()

            return await pdf_task

    pdf_response = asyncio.run(run())

    assert pdf_response.status_code == 200
    assert pdf_response.headers['content-type'] == 'application/pdf'
    assert pdf_response.content.startswith(b'%PDF')

def test_renders_are_serialized_per_process(monkeypatch):
    counter_lock = threading.Lock()
    in_flight = 0
    max_in_flight = 0

    def fake_write_pdf(self, *args, **kwargs):
        nonlocal in_flight, max_in_flight
        with counter_lock:
            in_flight += 1
            max_in_flight = max(max_in_flight, in_flight)
        try:
            time.sleep(0.05)
            return b"%PDF-1.4\n"
        finally:
            with counter_lock:
                in_flight -= 1

    monkeypatch.setattr(HTML, "write_pdf", fake_write_pdf)

    async def run():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as async_client:
            return await asyncio.gather(
                *(
                    async_client.post("/pdfs", json={"html": f"<h1>Doc {i}</h1>"})
                    for i in range(4)
                )
            )

    responses = asyncio.run(run())

    assert len(responses) == 4
    for response in responses:
        assert response.status_code == 200
        assert response.content.startswith(b'%PDF')
    assert max_in_flight == 1
