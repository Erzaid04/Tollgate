import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI
from fastapi.openapi.utils import get_openapi
from fastapi.security import HTTPBearer

from app.api.chat import router as chat_router
from app.api.health import router as health_router
from app.api.models import router as models_router
from app.core.config import get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging
from app.middleware.request_id import RequestIDMiddleware

logger = logging.getLogger(__name__)

# Declares the Bearer security scheme so Swagger UI shows an "Authorize" button.
# Routes opt in by depending on get_authenticated_key; /health stays public.
_bearer_scheme = HTTPBearer(auto_error=False)


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    # Share one AsyncClient across requests for HTTP connection pooling.
    async with httpx.AsyncClient() as http_client:
        application.state.http_client = http_client
        yield


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.LOG_LEVEL)

    application = FastAPI(
        title=settings.APP_NAME,
        version=settings.APP_VERSION,
        lifespan=lifespan,
    )
    application.add_middleware(RequestIDMiddleware)
    register_exception_handlers(application)
    application.include_router(health_router)
    application.include_router(chat_router)
    application.include_router(models_router)

    # Inject the Bearer security scheme into the generated OpenAPI spec so
    # the Swagger UI shows a global "Authorize" button for the Bearer token.
    def custom_openapi() -> dict:
        if application.openapi_schema:
            return application.openapi_schema
        schema = get_openapi(
            title=application.title,
            version=application.version,
            routes=application.routes,
        )
        schema.setdefault("components", {}).setdefault("securitySchemes", {})[
            "BearerAuth"
        ] = {"type": "http", "scheme": "bearer"}
        # Apply the scheme globally; /health overrides it with [] (public).
        schema["security"] = [{"BearerAuth": []}]
        application.openapi_schema = schema
        return schema

    application.openapi = custom_openapi  # type: ignore[method-assign]

    logger.info(
        "Starting %s v%s in %s mode",
        settings.APP_NAME,
        settings.APP_VERSION,
        settings.ENVIRONMENT,
    )
    return application


app = create_app()
