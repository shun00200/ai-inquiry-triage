import hmac
import logging
from contextlib import asynccontextmanager
from time import monotonic
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import HTTPBearer
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException

from app.classifiers import Classifier, make_classifier
from app.config import Settings
from app.database import session_factory
from app.repository import DomainError, Repository
from app.schemas import InquiryInput, InquiryView, ProcessingView, ReviewInput
from app.service import TriageService

logger = logging.getLogger("triage")


def error_response(code: str, status: int, request_id: str):
    return JSONResponse(
        {"error": {"code": code}, "request_id": request_id},
        status_code=status,
        headers={"Cache-Control": "no-store", "X-Request-ID": request_id},
    )


class RequestGuard:
    """Bound streamed request bodies before parsing; redact logs and unexpected failures."""

    def __init__(self, app, token: str):
        self.app, self.token = app, token

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        request_id, started = str(uuid4()), monotonic()
        scope.setdefault("state", {})["request_id"] = request_id
        headers = dict(scope["headers"])

        async def reject(code, status):
            await error_response(code, status, request_id)(scope, receive, send)

        if scope["path"] != "/health":
            authorization = headers.get(b"authorization", b"")
            expected = f"Bearer {self.token}".encode()
            if not hmac.compare_digest(authorization, expected):
                return await reject("unauthorized", 401)
        try:
            if int(headers.get(b"content-length", b"0")) > 65_536:
                return await reject("payload_too_large", 413)
        except ValueError:
            return await reject("invalid_request", 422)
        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            if len(body) + len(chunk) > 65_536:
                return await reject("payload_too_large", 413)
            body.extend(chunk)
            if not message.get("more_body", False):
                break
        consumed = False

        async def replay():
            nonlocal consumed
            if not consumed:
                consumed = True
                return {"type": "http.request", "body": bytes(body), "more_body": False}
            return await receive()

        response_started = False

        async def safe_send(message):
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
                message["headers"] = list(message.get("headers", [])) + [
                    (b"x-request-id", request_id.encode()),
                    (b"cache-control", b"no-store"),
                    (b"x-content-type-options", b"nosniff"),
                ]
                logger.info(
                    "request_id=%s status=%s duration_ms=%d",
                    request_id,
                    message["status"],
                    int((monotonic() - started) * 1000),
                )
            await send(message)

        try:
            await self.app(scope, replay, safe_send)
        except Exception:
            # Never log repr/traceback: DB or third-party exceptions can contain input/secrets.
            logger.error("request_id=%s code=internal_error", request_id)
            if not response_started:
                await reject("internal_error", 500)


def create_app(settings: Settings | None = None, classifier: Classifier | None = None) -> FastAPI:
    settings = settings or Settings()
    engine, sessions = session_factory(settings)
    repository = Repository(sessions)
    service = TriageService(
        repository, classifier or make_classifier(settings), settings.review_threshold
    )

    @asynccontextmanager
    async def lifespan(app):
        yield
        engine.dispose()

    app = FastAPI(
        title="AI Inquiry Triage / Synthetic MVP",
        version="0.1.0",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.repository = repository
    app.state.engine = engine
    app.add_middleware(RequestGuard, token=settings.api_auth_token.get_secret_value())
    bearer = HTTPBearer(auto_error=False)

    @app.exception_handler(DomainError)
    async def domain_error(request: Request, error: DomainError):
        return error_response(error.code, error.status, request.state.request_id)

    @app.exception_handler(SQLAlchemyError)
    async def storage_error(request: Request, error: SQLAlchemyError):
        return error_response("storage_unavailable", 503, request.state.request_id)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, error: RequestValidationError):
        return error_response("invalid_request", 422, request.state.request_id)

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, error: HTTPException):
        code = "not_found" if error.status_code == 404 else "invalid_request"
        return error_response(code, error.status_code, request.state.request_id)

    @app.get("/health")
    def health():
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        return {"status": "ok"}

    @app.get("/openapi.json", include_in_schema=False, dependencies=[Depends(bearer)])
    def openapi():
        return app.openapi()

    @app.post(
        "/v1/inquiries",
        response_model=InquiryView,
        status_code=201,
        dependencies=[Depends(bearer)],
        responses={200: {}, 202: {}, 409: {}, 503: {}},
    )
    def submit(payload: InquiryInput, response: Response):
        view, status = service.submit(payload)
        response.status_code = status
        if isinstance(view, ProcessingView):
            response.headers["Retry-After"] = "5"
        return view

    @app.get(
        "/v1/inquiries/{inquiry_id}", response_model=InquiryView, dependencies=[Depends(bearer)]
    )
    def get_inquiry(inquiry_id: UUID):
        return repository.get(inquiry_id)

    @app.patch(
        "/v1/inquiries/{inquiry_id}/review",
        response_model=InquiryView,
        dependencies=[Depends(bearer)],
    )
    def review(inquiry_id: UUID, payload: ReviewInput):
        return repository.review(inquiry_id, payload)

    return app
