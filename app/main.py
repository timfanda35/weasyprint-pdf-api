import asyncio
import io
import threading

from fastapi import FastAPI, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from weasyprint import HTML

class PrintPdfRequest(BaseModel):
    html: str
    filename: str = 'weasyprint'

# https://fastapi.tiangolo.com/
app = FastAPI()

# WeasyPrint (Pango/GObject/Fontconfig via CFFI) is not thread-safe under
# concurrent multithreaded rendering. Serialize renders per worker process on
# the event loop while running the CPU-bound render off-loop in a worker thread.
_render_locks: dict[asyncio.AbstractEventLoop, asyncio.Lock] = {}
_render_locks_guard = threading.Lock()
_render_thread_lock = threading.Lock()


def _get_render_lock() -> asyncio.Lock:
    loop = asyncio.get_running_loop()
    lock = _render_locks.get(loop)
    if lock is None:
        with _render_locks_guard:
            for existing_loop in list(_render_locks):
                if existing_loop.is_closed():
                    del _render_locks[existing_loop]
            lock = _render_locks.setdefault(loop, asyncio.Lock())
    return lock


def _render_pdf(html: str) -> bytes:
    with _render_thread_lock:
        return HTML(string=html).write_pdf()


@app.post("/pdfs")
async def print_pdf(response: Response, body: PrintPdfRequest):
    # https://doc.courtbouillon.org/weasyprint/stable/first_steps.html#rendering-to-a-single-file
    async with _get_render_lock():
        byte_string = await asyncio.to_thread(_render_pdf, body.html)

    if not body.filename.strip():
        filename = 'weasyprint'
    else:
        filename = body.filename.strip()

    headers = {
        'Content-Type': 'application/pdf',
        'Content-Disposition': '%s; name="%s"; filename="%s.%s"' % (
            'attachment',
            filename,
            filename,
            'pdf'
        )
    }
    return StreamingResponse(io.BytesIO(byte_string), headers=headers)
