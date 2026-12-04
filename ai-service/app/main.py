"""FastAPI 应用入口。

这个模块只负责组装 HTTP 应用。Agent 工作流、模型调用和 Java 客户端会放在各自
的模块中，避免应用入口随着功能增加而变成难以测试的大文件。
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from app.api.artifact_reviews import router as artifact_reviews_router
from app.api.model_status import router as model_status_router
from app.api.plan_adjustments import build_plan_adjustment_service
from app.api.plan_adjustments import router as plan_adjustments_router
from app.api.quiz_generation import router as quiz_generation_router
from app.assessment.evaluation import CodingEvaluationWorker, DeepSeekCodingEvaluator
from app.assessment.generator import DeepSeekQuizGenerator
from app.assessment.service import (
    RoadmapDiagnosticWorker,
    RoadmapGraduationWorker,
    RoadmapQuizWorker,
)
from app.clients.java_backend import JavaBackendClient
from app.core.request_context import (
    REQUEST_ID_HEADER,
    bind_request_id,
    current_request_id,
    reset_request_id,
)
from app.core.settings import get_settings
from app.material.analysis import DeepSeekMaterialAnalyzer, MaterialAnalyzer
from app.material.processing import MaterialProcessingService
from app.observability.safe_logging import install_secret_redaction
from app.observability.usage import ModelPurpose, drain_pending_usage_reports
from app.persistence.lifecycle import open_agent_persistence
from app.providers.credentials import CredentialProvider, CredentialResolver, resolve_owner_model_config
from app.providers.model_factory import ModelConfigurationError, create_chat_model
from app.retrieval.factory import get_hybrid_index
from app.scheduler.concurrent_runner import BoundedConcurrentJobRunner
from app.scheduler.proactive_automation import ProactiveAutomationWorker
from app.search.service import WebSearchService
from app.search.tavily import TavilySearchClient
from app.search.web_fetcher import SafeWebFetcher

logger = logging.getLogger(__name__)
install_secret_redaction()
_material_processing_service: MaterialProcessingService | None = None
_coding_evaluation_worker: CodingEvaluationWorker | None = None
_roadmap_quiz_worker: RoadmapQuizWorker | None = None
_roadmap_diagnostic_worker: RoadmapDiagnosticWorker | None = None
_roadmap_graduation_worker: RoadmapGraduationWorker | None = None

_worker_runners: dict[str, BoundedConcurrentJobRunner] = {}
_accepting_worker_polls = True


async def drain_worker(
    queue: str,
    worker_id: str,
    process_once: Callable[[str], Awaitable[bool]],
    concurrency: int,
    timeout: float,
) -> None:
    if not _accepting_worker_polls:
        return
    runner = _worker_runners.get(queue)
    if runner is None:
        runner = BoundedConcurrentJobRunner(queue, worker_id, process_once, concurrency, timeout)
        _worker_runners[queue] = runner
    await runner.drain()


async def build_owner_material_analyzer(
    owner_id: str,
    settings,
    java: JavaBackendClient,
) -> MaterialAnalyzer:
    resolver = CredentialResolver(java, settings)
    model_config = await resolve_owner_model_config(resolver, owner_id, settings)
    return MaterialAnalyzer(DeepSeekMaterialAnalyzer(create_chat_model(
        settings, model_config.api_key, model_config=model_config,
        owner_id=owner_id, purpose=ModelPurpose.MATERIAL_ANALYSIS)))


async def build_owner_coding_evaluator(
    owner_id: str,
    settings,
    java: JavaBackendClient,
) -> DeepSeekCodingEvaluator:
    resolver = CredentialResolver(java, settings)
    model_config = await resolve_owner_model_config(resolver, owner_id, settings)
    return DeepSeekCodingEvaluator(create_chat_model(
        settings, model_config.api_key, model_config=model_config,
        owner_id=owner_id, purpose=ModelPurpose.CODE_EVALUATION))


async def build_owner_adjustment_service(
    owner_id: str,
    settings,
    java: JavaBackendClient,
):
    resolver = CredentialResolver(java, settings)
    model_config = await resolve_owner_model_config(resolver, owner_id, settings)
    return build_plan_adjustment_service(
        settings, model_config.api_key, model_config=model_config,
        owner_id=owner_id, purpose=ModelPurpose.PLAN_ADJUSTMENT)


async def run_nightly_adjustment_job() -> None:
    """消费 Java 主动自动化租约队列。"""

    settings = get_settings()
    try:
        java = JavaBackendClient(settings)

        async def service_for(owner_id: str):
            return await build_owner_adjustment_service(owner_id, settings, java)

        worker = ProactiveAutomationWorker(
            java,
            worker_id=settings.automation_worker_id,
            adjustment_service_factory=service_for,
        )

        async def process(worker_id: str) -> bool:
            return await worker.run_once(datetime.now(UTC), worker_id)

        await drain_worker("automation", settings.automation_worker_id, process,
                           settings.automation_worker_concurrency, settings.worker_job_timeout_seconds)
    except ModelConfigurationError:
        logger.warning("未配置模型，跳过本轮夜间计划调整")
    except Exception:
        logger.exception("夜间计划调整任务执行失败")


async def run_material_processing_job() -> None:
    """消费资料解析队列。"""

    settings = get_settings()
    global _material_processing_service
    try:
        if _material_processing_service is None:
            java = JavaBackendClient(settings)

            async def analyzer_for(owner_id: str):
                return await build_owner_material_analyzer(owner_id, settings, java)

            _material_processing_service = MaterialProcessingService(
                java,
                None,
                analyzer_factory=analyzer_for,
                worker_id=settings.material_worker_id,
                lease_seconds=settings.worker_job_lease_seconds,
                index=get_hybrid_index(
                    settings.qdrant_path,
                    settings.fastembed_cache_path,
                    qdrant_url=settings.qdrant_url,
                    api_key=settings.qdrant_api_key,
                    timeout=settings.qdrant_timeout_seconds,
                ),
                web_fetcher=SafeWebFetcher(),
            )
        await drain_worker("material", settings.material_worker_id,
                           _material_processing_service.process_once,
                           settings.material_worker_concurrency, settings.worker_job_timeout_seconds)
    except ModelConfigurationError:
        logger.warning("未配置模型，暂不处理普通资料")
    except Exception:
        logger.exception("资料处理任务执行失败")


async def run_coding_evaluation_job() -> None:
    """异步评估一批代码文本；用户代码不会在本服务中执行。"""

    settings = get_settings()
    global _coding_evaluation_worker
    try:
        if _coding_evaluation_worker is None:
            java = JavaBackendClient(settings)

            async def evaluator_for(owner_id: str):
                return await build_owner_coding_evaluator(owner_id, settings, java)

            _coding_evaluation_worker = CodingEvaluationWorker(
                java,
                None,
                evaluator_factory=evaluator_for,
                worker_id=settings.coding_evaluation_worker_id,
            )
        await drain_worker("coding", settings.coding_evaluation_worker_id,
                           _coding_evaluation_worker.process_once,
                           settings.coding_worker_concurrency, settings.worker_job_timeout_seconds)
    except ModelConfigurationError:
        logger.warning("未配置模型，暂不评估代码文本")
    except Exception:
        logger.exception("代码文本评估任务执行失败")


async def run_roadmap_quiz_job() -> None:
    """并发消费路线测验、诊断和毕业测验队列。"""

    settings = get_settings()
    global _roadmap_quiz_worker, _roadmap_diagnostic_worker, _roadmap_graduation_worker
    try:
        if _roadmap_quiz_worker is None:
            java = JavaBackendClient(settings)
            resolver = CredentialResolver(java, settings)

            async def generator_for(owner_id: str):
                model_config = await resolve_owner_model_config(resolver, owner_id, settings)
                return DeepSeekQuizGenerator(create_chat_model(
                    settings, model_config.api_key, model_config=model_config,
                    owner_id=owner_id, purpose=ModelPurpose.QUIZ_GENERATION))

            async def web_search_for(owner_id: str):
                key = await resolver.resolve(owner_id, CredentialProvider.TAVILY)
                return WebSearchService(
                    TavilySearchClient(key, base_url=settings.tavily_base_url),
                    java,
                )

            _roadmap_quiz_worker = RoadmapQuizWorker(
                java,
                None,
                None,
                generator_factory=generator_for,
                web_search_factory=web_search_for,
                worker_id=settings.roadmap_quiz_worker_id,
                model_name=settings.model_name,
            )
        if _roadmap_diagnostic_worker is None:
            diagnostic_java = JavaBackendClient(settings)
            diagnostic_resolver = CredentialResolver(diagnostic_java, settings)

            async def diagnostic_generator_for(owner_id: str):
                model_config = await resolve_owner_model_config(
                    diagnostic_resolver, owner_id, settings
                )
                return DeepSeekQuizGenerator(create_chat_model(
                    settings, model_config.api_key, model_config=model_config,
                    owner_id=owner_id, purpose=ModelPurpose.QUIZ_GENERATION))

            _roadmap_diagnostic_worker = RoadmapDiagnosticWorker(
                diagnostic_java,
                None,
                generator_factory=diagnostic_generator_for,
                worker_id=settings.roadmap_quiz_worker_id + "-diagnostic",
                model_name=settings.model_name,
            )
        if _roadmap_graduation_worker is None:
            graduation_java = JavaBackendClient(settings)
            graduation_resolver = CredentialResolver(graduation_java, settings)

            async def graduation_generator_for(owner_id: str):
                model_config = await resolve_owner_model_config(
                    graduation_resolver, owner_id, settings
                )
                return DeepSeekQuizGenerator(create_chat_model(
                    settings, model_config.api_key, model_config=model_config,
                    owner_id=owner_id, purpose=ModelPurpose.QUIZ_GENERATION))

            _roadmap_graduation_worker = RoadmapGraduationWorker(
                graduation_java,
                None,
                generator_factory=graduation_generator_for,
                worker_id=settings.roadmap_quiz_worker_id + "-graduation",
                model_name=settings.model_name,
            )
        await asyncio.gather(*(
            drain_worker(queue, base_id, worker.process_once,
                         settings.roadmap_quiz_worker_concurrency, settings.worker_job_timeout_seconds)
            for queue, base_id, worker in (
                ("quiz", settings.roadmap_quiz_worker_id, _roadmap_quiz_worker),
                ("diagnostic", settings.roadmap_quiz_worker_id + "-diagnostic", _roadmap_diagnostic_worker),
                ("graduation", settings.roadmap_quiz_worker_id + "-graduation", _roadmap_graduation_worker),
            )
        ))
    except ModelConfigurationError:
        logger.warning("未配置模型，暂不生成路线节点测验")
    except Exception:
        logger.exception("路线节点测验生成任务执行失败")


@asynccontextmanager
async def lifespan(application: FastAPI):
    global _roadmap_quiz_worker, _roadmap_diagnostic_worker, _roadmap_graduation_worker
    # Uvicorn 可能在导入 app 后重建 handler；启动阶段再次幂等安装，确保生产日志
    # 也经过敏感字段脱敏。
    install_secret_redaction()
    settings = get_settings()
    persistence = await open_agent_persistence(settings)
    scheduler = None
    scheduler_started = False
    original_error: BaseException | None = None
    try:
        application.state.agent_persistence = persistence
        scheduler = AsyncIOScheduler(timezone="UTC")
        scheduler.add_job(
            run_nightly_adjustment_job,
            "interval",
            minutes=settings.nightly_adjustment_interval_minutes,
            id="nightly-plan-adjustments",
            coalesce=True,
            max_instances=1,
            replace_existing=True,
        )
        scheduler.add_job(
            run_material_processing_job,
            "interval",
            seconds=settings.material_processing_interval_seconds,
            id="material-processing",
            coalesce=True,
            max_instances=1,
            replace_existing=True,
        )
        scheduler.add_job(
            run_coding_evaluation_job,
            "interval",
            seconds=settings.coding_evaluation_interval_seconds,
            id="coding-evaluation",
            coalesce=True,
            max_instances=1,
            replace_existing=True,
        )
        scheduler.add_job(
            run_roadmap_quiz_job,
            "interval",
            seconds=settings.roadmap_quiz_interval_seconds,
            id="roadmap-quiz-generation",
            coalesce=True,
            max_instances=1,
            replace_existing=True,
        )
        _accepting_worker_polls = True
        scheduler.start()
        scheduler_started = True
        yield
    except BaseException as exc:
        original_error = exc
        raise
    finally:
        _accepting_worker_polls = False
        _roadmap_quiz_worker = _roadmap_diagnostic_worker = _roadmap_graduation_worker = None
        _material_processing_service = _coding_evaluation_worker = None
        cleanup_errors: list[Exception] = []
        if scheduler_started and scheduler is not None:
            try:
                scheduler.pause()
                await asyncio.gather(*(
                    runner.shutdown(timeout=settings.worker_job_timeout_seconds)
                    for runner in _worker_runners.values()
                ))
            except Exception as exc:
                cleanup_errors.append(exc)
            try:
                scheduler.shutdown(wait=False)
            except Exception as exc:
                cleanup_errors.append(exc)
        _worker_runners.clear()
        # 优雅关停前排空已派发但未完成的用量上报，避免成功的模型调用丢失计费证据。
        try:
            await drain_pending_usage_reports()
        except Exception as exc:
            cleanup_errors.append(exc)
        for state_name in ("agent_persistence",):
            if hasattr(application.state, state_name):
                delattr(application.state, state_name)
        try:
            await persistence.close()
        except Exception as exc:
            cleanup_errors.append(exc)
        if cleanup_errors:
            if original_error is not None:
                for cleanup_error in cleanup_errors:
                    logger.error(
                        "FastAPI 启动或运行失败后的资源清理也发生异常",
                        exc_info=(
                            type(cleanup_error),
                            cleanup_error,
                            cleanup_error.__traceback__,
                        ),
                    )
            else:
                raise ExceptionGroup("FastAPI 生命周期资源清理失败", cleanup_errors)


app = FastAPI(
    title="StudyPilot AI Service",
    version="0.1.0",
    lifespan=lifespan,
)


@app.middleware("http")
async def request_correlation(request: Request, call_next):
    """贯穿 FastAPI 与所有 httpx 下游请求的关联标识。"""

    token = bind_request_id(request.headers.get(REQUEST_ID_HEADER))
    try:
        request_id = current_request_id() or ""
        try:
            response = await call_next(request)
        except Exception:
            # 不记录 query/body/header，只保留安全路径与关联 ID；日志过滤器负责
            # 对异常 traceback 中意外出现的凭据做最后一道脱敏。
            logger.exception(
                "http.request.failed requestId=%s method=%s path=%s",
                request_id,
                request.method,
                request.url.path,
            )
            response = JSONResponse(
                status_code=500,
                content={
                    "code": "INTERNAL_ERROR",
                    "message": "服务内部错误",
                },
            )
        response.headers[REQUEST_ID_HEADER] = request_id
        return response
    finally:
        reset_request_id(token)


app.include_router(model_status_router)
app.include_router(plan_adjustments_router)
app.include_router(quiz_generation_router)
app.include_router(artifact_reviews_router)


@app.get("/metrics", include_in_schema=False)
async def metrics() -> Response:
    """Prometheus 抓取端点；不包含 owner、请求 ID、正文或凭据标签。"""

    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.get("/health")
async def health() -> dict[str, str]:
    """返回进程级健康状态。

    健康检查不依赖模型 API Key 或 Java 后端，因此配置尚未完成时也能用于判断
    Python 服务本身是否已经成功启动。
    """

    return {"status": "UP", "service": "studypilot-ai"}
