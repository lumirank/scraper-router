"""Worker websocket route."""

from fastapi import APIRouter, WebSocket

from controllers import worker_socket

router = APIRouter()


@router.websocket("/ws/worker")
async def worker_socket_route(websocket: WebSocket):
    """Worker websocket, protocol in docs/websocket_protocol.md."""
    await worker_socket.serve(websocket)
