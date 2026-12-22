from pathlib import Path
import httpx
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, StreamingResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

PUBLIC = Path(__file__).parent / "public"
API = "http://127.0.0.1:8010"
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


@app.get("/search")
def search():
    return FileResponse(PUBLIC / "search.html")


@app.get("/analysis")
def analysis():
    return FileResponse(PUBLIC / "analysis.html")


@app.get("/rules")
def rules():
    return FileResponse(PUBLIC / "rules.html")


@app.api_route("/api/{path:path}", methods=["GET", "POST"])
async def proxy(request: Request, path: str):
    headers = {k: v for k, v in request.headers.items()
               if k in ("content-type", "content-length", "x-role")}
    client = httpx.AsyncClient(trust_env=False, timeout=180)
    try:
        upstream = client.build_request(
            request.method, API + str(request.url.path),
            params=request.query_params, headers=headers,
            content=request.stream() if request.method == "POST" else None)
        response = await client.send(upstream, stream=True)
    except httpx.HTTPError:
        await client.aclose()
        return JSONResponse({"detail": "后端服务不可用"}, status_code=502)

    async def body():
        try:
            async for chunk in response.aiter_bytes():
                yield chunk
        finally:
            await response.aclose()
            await client.aclose()

    return StreamingResponse(body(), status_code=response.status_code,
                             headers={"content-type": response.headers["content-type"]})


app.mount("/", StaticFiles(directory=PUBLIC, html=True))

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=5173)
