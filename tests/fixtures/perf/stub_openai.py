"""Stub OpenAI-compatible chat endpoint that streams short tokens. A fixture for `quollity perf`, not a model."""
import asyncio, json, time, uuid
from fastapi import FastAPI, Request
from fastapi.responses import StreamingResponse, JSONResponse
app = FastAPI()

@app.post("/v1/chat/completions")
async def chat(req: Request):
    body = await req.json()
    n = int(body.get("max_tokens") or 16)
    if body.get("stream"):
        async def gen():
            cid = f"chatcmpl-{uuid.uuid4().hex[:8]}"
            for i in range(n):
                await asyncio.sleep(0.01)
                chunk = {"id": cid, "object": "chat.completion.chunk", "created": int(time.time()), "model": body.get("model", "stub"),
                         "choices": [{"index": 0, "delta": {"content": f"tok{i} "}, "finish_reason": None}]}
                yield f"data: {json.dumps(chunk)}\n\n"
            done = {"id": cid, "object": "chat.completion.chunk", "created": int(time.time()), "model": body.get("model", "stub"),
                    "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]}
            yield f"data: {json.dumps(done)}\n\n"
            yield "data: [DONE]\n\n"
        return StreamingResponse(gen(), media_type="text/event-stream")
    await asyncio.sleep(0.01 * n)
    return JSONResponse({"id": "chatcmpl-x", "object": "chat.completion", "created": int(time.time()), "model": body.get("model", "stub"),
                         "choices": [{"index": 0, "message": {"role": "assistant", "content": " ".join(f"tok{i}" for i in range(n))}, "finish_reason": "stop"}],
                         "usage": {"prompt_tokens": 32, "completion_tokens": n, "total_tokens": 32 + n}})
