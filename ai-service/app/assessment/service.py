"""自适应题目配比和测验生成编排。"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from contextlib import suppress
from datetime import date
from typing import Any, Protocol
from urllib.parse import urlparse

from app.assessment.models import (
    Difficulty,
    GeneratedQuiz,
    QuestionType,
    QuizSource,
    WebSearchPolicy,
)
from app.clients.java_backend import JavaBackendError
from app.retrieval.models import RetrievedEvidence
from app.schemas.learning import LearningContext, LearningTask
from app.search.models import WebSearchOutcome

logger = logging.getLogger(__name__)


class RoadmapQuizLeaseLostError(RuntimeError):
    """Java 已明确拒绝当前租约，Worker 必须停止昂贵的生成流程。"""


class QuizMix(dict[QuestionType, int]):
    def __init__(
        self,
        single: int,
        multiple: int,
        coding: int,
        difficulty: Difficulty,
    ) -> None:
        super().__init__(
            {
                QuestionType.SINGLE_CHOICE: single,
                QuestionType.MULTIPLE_CHOICE: multiple,
                QuestionType.CODING: coding,
            }
        )
        self.difficulty = difficulty


class QuizGenerationPolicy:
    @staticmethod
    def for_mastery(score: float | None) -> QuizMix:
        if score is None or score < 40:
            return QuizMix(3, 1, 1, Difficulty.EASY)
        if score < 70:
            return QuizMix(2, 1, 2, Difficulty.MEDIUM)
        return QuizMix(1, 1, 3, Difficulty.HARD)


class PrivateAssessmentSourceError(ValueError):
    pass


class AssessmentTaskNotFoundError(LookupError):
    pass


class InvalidGeneratedQuizError(RuntimeError):
    pass


def humanize_quiz_generation_error(exc: BaseException) -> str:
    """将模型/网络/校验异常翻译为面向用户的可读中文原因（不含敏感凭据）。"""

    chain: list[BaseException] = []
    cur: BaseException | None = exc
    while cur is not None and len(chain) < 6:
        chain.append(cur)
        cur = cur.__cause__ or cur.__context__

    for err in chain:
        name = type(err).__name__
        status = getattr(err, "status_code", None)
        msg = str(err).lower()
        if name == "ModelConfigurationError":
            return "尚未配置可用的 AI 模型或 API Key，请前往设置完成配置"
        if name == "ModelBudgetExceededError":
            return "已超出当前模型调用预算限制，请调整预算或稍后再试"
        if name == "AuthenticationError" or status == 401 or "authentication_error" in msg:
            return "模型 API Key 无效、已禁用或填写错误，请前往设置检查并更新 API Key"
        if name == "PermissionDeniedError" or status == 403:
            return "模型网关拒绝访问（权限不足或套餐受限），请检查账号权限或更换模型"
        if name == "RateLimitError" or status == 429:
            return "模型接口触发限流或额度不足，请稍后重试或检查账户余额"
        if isinstance(err, TimeoutError) or "Timeout" in name:
            return "模型服务响应超时，请稍后点击重试或更换响应更快的模型"
        if "ConnectError" in name or "APIConnectionError" in name:
            return "无法连接到模型服务网关，请检查网络或 Base URL 配置"

    if isinstance(exc, InvalidGeneratedQuizError):
        detail = str(exc.__cause__ or exc).strip()
        if detail:
            return detail[:180]
        return "AI 返回的题目格式不符合要求，请稍后重试"

    detail = str(exc).strip()
    if detail:
        return detail[:180]
    return f"AI 服务调用异常（{type(exc).__name__}）"


class AssessmentJavaBackend(Protocol):
    async def get_learning_context(self, owner_id: str) -> LearningContext: ...

    async def create_quiz(self, payload: dict[str, Any]) -> dict[str, Any]: ...


class AssessmentRetriever(Protocol):
    async def search(self, owner_id: str, query: str) -> list[RetrievedEvidence]: ...


class AssessmentWebSearch(Protocol):
    async def search(
        self, owner_id: str, query: str, *, include_domains: tuple[str, ...] = ()
    ) -> WebSearchOutcome: ...


class QuizGenerator(Protocol):
    async def generate(
        self,
        *,
        task: LearningTask,
        mix: QuizMix,
        sources: list[QuizSource],
    ) -> GeneratedQuiz: ...


class QuizGenerationService:
    def __init__(
        self,
        java_backend: AssessmentJavaBackend,
        retriever: AssessmentRetriever,
        web_search: AssessmentWebSearch,
        generator: QuizGenerator,
        *,
        model_name: str = "deepseek",
    ) -> None:
        self._java = java_backend
        self._retriever = retriever
        self._web = web_search
        self._generator = generator
        self._model_name = model_name[:100]

    async def generate(
        self,
        owner_id: str,
        task_id: str,
        web_policy: WebSearchPolicy,
    ) -> dict[str, Any]:
        context = await self._java.get_learning_context(owner_id)
        task = next((item for item in context.tasks if item.id == task_id), None)
        if task is None:
            raise AssessmentTaskNotFoundError("学习任务不存在或不属于当前用户")
        evidence = await self._retriever.search(owner_id, task.title)
        if any(
            item.privacy_level in {"SENSITIVE", "LOCAL_ONLY"} for item in evidence
        ):
            raise PrivateAssessmentSourceError(
                "命中隐私资料，未向 DeepSeek 或 Tavily 发送题目上下文"
            )
        sources = [self._material_source(item) for item in evidence]
        if self._should_search(task.title, web_policy):
            outcome = await self._web.search(owner_id, task.title)
            sources.extend(
                QuizSource(
                    source_type="WEB",
                    web_result_id=item.result_id,
                    title=item.title,
                    locator=item.url,
                    snippet=item.snippet,
                )
                for item in outcome.results
            )
        if not sources:
            sources.append(
                QuizSource(
                    source_type="MODEL_KNOWLEDGE",
                    title="模型稳定基础知识",
                    locator="模型常识",
                    snippet=f"围绕学习任务“{task.title}”生成基础概念练习。",
                )
            )
        score = min((item.score for item in context.mastery), default=None)
        mix = QuizGenerationPolicy.for_mastery(score)
        generated = await self._generator.generate(
            task=task,
            mix=mix,
            sources=sources,
        )
        self._validate_generated(generated, mix, len(sources))
        questions: list[dict[str, Any]] = []
        for question in generated.questions:
            payload = question.model_dump(
                by_alias=True,
                mode="json",
                exclude={"source_indexes"},
            )
            payload["sources"] = [
                sources[index].model_dump(by_alias=True, mode="json", exclude_none=True)
                for index in question.source_indexes
            ]
            questions.append(payload)
        payload = {
            "ownerId": owner_id,
            "taskId": task_id,
            "title": generated.title,
            "modelName": self._model_name,
            "questions": questions,
        }
        return await self._java.create_quiz(payload)

    @staticmethod
    def _material_source(item: RetrievedEvidence) -> QuizSource:
        return QuizSource(
            source_type="MATERIAL",
            material_id=item.material_id,
            title=item.title,
            locator=item.locator,
            snippet=item.text,
        )

    @staticmethod
    def _should_search(query: str, policy: WebSearchPolicy) -> bool:
        if policy == WebSearchPolicy.ENABLED:
            return True
        if policy == WebSearchPolicy.DISABLED:
            return False
        lowered = query.lower()
        return any(
            marker in lowered
            for marker in ("当前", "最新", "版本", "api", "current", "latest", "version")
        )

    @staticmethod
    def _validate_generated(
        quiz: GeneratedQuiz,
        mix: QuizMix,
        source_count: int,
    ) -> None:
        counts = {question_type: 0 for question_type in QuestionType}
        for question in quiz.questions:
            counts[question.type] += 1
            if question.difficulty != mix.difficulty:
                raise InvalidGeneratedQuizError("题目难度与掌握度策略不一致")
            if any(index < 0 or index >= source_count for index in question.source_indexes):
                raise InvalidGeneratedQuizError("题目引用了不存在的来源")
        if any(counts[item] != mix[item] for item in QuestionType):
            raise InvalidGeneratedQuizError("模型题型配比不符合自适应策略")


class RoadmapQuizWorker:
    """领取 Java 持久化任务并生成受节点图约束的五题测验。"""

    def __init__(
        self,
        backend: Any,
        generator: Any,
        web_search: Any,
        *,
        generator_factory: Callable[[str], Awaitable[Any]] | None = None,
        web_search_factory: Callable[[str], Awaitable[Any]] | None = None,
        worker_id: str,
        model_name: str,
        heartbeat_interval_seconds: float = 30,
    ) -> None:
        self._backend = backend
        self._generator = generator
        self._web_search = web_search
        self._generator_factory = generator_factory
        self._web_search_factory = web_search_factory
        self._worker_id = worker_id
        self._model_name = model_name
        self._heartbeat_interval_seconds = heartbeat_interval_seconds

    async def process_once(self, worker_id: str | None = None) -> bool:
        worker_id = worker_id or self._worker_id
        job = await self._backend.claim_roadmap_quiz_job(worker_id)
        if job is None:
            return False
        job_id = job["id"]
        lease_token = job["leaseToken"]
        stop_heartbeat = asyncio.Event()
        lease_lost = asyncio.Event()
        heartbeat = asyncio.create_task(
            self._heartbeat(job_id, worker_id, lease_token, stop_heartbeat, lease_lost)
        )
        try:
            context = await self._backend.get_roadmap_quiz_context(
                job_id, worker_id, lease_token
            )
            sources = self._catalog_sources(context)
            if self._is_explicitly_time_sensitive(context):
                sources.extend(await self._official_web_sources(context))
            recent = set(context.get("recentQuestionSignatures", []))
            generator = self._generator
            if self._generator_factory is not None:
                generator = await self._generator_factory(job["ownerId"])
            generated = await self._while_lease_is_active(
                generator.generate_node_quiz(
                    context=context,
                    sources=sources,
                    recent_signatures=recent,
                ),
                lease_lost,
            )
            self._validate_node_quiz(generated, context, recent, sources)
            questions = []
            for question in generated.questions:
                payload = question.model_dump(
                    by_alias=True,
                    mode="json",
                    exclude={"source_indexes"},
                )
                payload["sources"] = [
                    source.model_dump(by_alias=True, mode="json", exclude_none=True)
                    for index, source in enumerate(sources)
                    if index in question.source_indexes
                ]
                questions.append(payload)
            quiz_payload = {
                # 所有归属和路线绑定都由 Java 根据已加锁的 job 注入，
                # Python 只提交模型生成的内容，不能伪造 owner 或节点范围。
                "title": generated.title,
                "modelName": str(getattr(generator, "model_name", None) or self._model_name)[:100],
                "questions": questions,
            }
            try:
                await self._backend.complete_roadmap_quiz_job(
                    job_id, worker_id, lease_token, quiz_payload
                )
            except JavaBackendError as exc:
                if exc.status_code is not None:
                    raise
                await self._backend.complete_roadmap_quiz_job(
                    job_id, worker_id, lease_token, quiz_payload
                )
        except RoadmapQuizLeaseLostError:
            logger.info("路线测验任务租约已失效，停止生成: %s", job_id)
        except Exception as exc:
            try:
                await self._backend.fail_roadmap_quiz_job(
                    job_id,
                    worker_id,
                    lease_token,
                    humanize_quiz_generation_error(exc),
                )
            except Exception:
                logger.warning("路线测验失败回报被租约 fencing 拒绝", exc_info=True)
        finally:
            stop_heartbeat.set()
            await heartbeat
        return True

    async def _heartbeat(
        self,
        job_id: str,
        worker_id: str,
        lease_token: str,
        stopped: asyncio.Event,
        lease_lost: asyncio.Event,
    ) -> None:
        while True:
            try:
                await asyncio.wait_for(
                    stopped.wait(), timeout=self._heartbeat_interval_seconds
                )
                return
            except TimeoutError:
                try:
                    await self._backend.heartbeat_roadmap_quiz_job(
                        job_id, worker_id, lease_token
                    )
                except JavaBackendError as exc:
                    if exc.status_code in {404, 409}:
                        lease_lost.set()
                        return
                    logger.warning("路线测验任务心跳失败", exc_info=True)
                except Exception:
                    # 心跳失败可能只是短暂的网络故障；最终 complete/fail 仍由
                    # Java 的 leaseToken fencing 决定该 Worker 是否有写权限。
                    logger.warning("路线测验任务心跳失败", exc_info=True)

    @staticmethod
    async def _while_lease_is_active(awaitable, lease_lost: asyncio.Event):
        generation = asyncio.create_task(awaitable)
        lost = asyncio.create_task(lease_lost.wait())
        try:
            await asyncio.wait(
                {generation, lost}, return_when=asyncio.FIRST_COMPLETED
            )
            if lease_lost.is_set():
                generation.cancel()
                with suppress(asyncio.CancelledError):
                    await generation
                raise RoadmapQuizLeaseLostError
            return await generation
        finally:
            lost.cancel()
            with suppress(asyncio.CancelledError):
                await lost

    @staticmethod
    def _catalog_sources(context: dict[str, Any]) -> list[QuizSource]:
        nodes = [context["node"], *context.get("directPrerequisites", [])]
        sources: list[QuizSource] = []
        for node in nodes:
            core_points = [
                *node.get("objectives", []),
                *node.get("highFrequency", []),
                *node.get("commonMistakes", []),
            ]
            if not core_points:
                core_points = [
                    item.get("prompt", "") if isinstance(item, dict) else item
                    for item in node.get("quizBlueprint", [])
                ]
            sources.append(
                QuizSource(
                    source_type="ROADMAP_CATALOG",
                    title=node["title"],
                    locator=f"roadmap-node:{node['id']}",
                    snippet="；".join(point for point in core_points if point),
                )
            )
        return sources

    @staticmethod
    def _is_explicitly_time_sensitive(context: dict[str, Any]) -> bool:
        return any(
            isinstance(item, dict) and item.get("timeSensitive") is True
            for item in context["node"].get("quizBlueprint", [])
        )

    async def _official_web_sources(self, context: dict[str, Any]) -> list[QuizSource]:
        web_search = self._web_search
        if self._web_search_factory is not None:
            web_search = await self._web_search_factory(context["ownerId"])
        if web_search is None:
            return []
        allowed = tuple(context.get("officialDomains", []))
        outcome = await web_search.search(
            context["ownerId"],
            context["node"]["title"],
            include_domains=allowed,
        )
        return [
            QuizSource(
                source_type="WEB",
                web_result_id=result.result_id,
                title=result.title,
                locator=result.url,
                snippet=result.snippet,
            )
            for result in outcome.results
            if self._is_official(result.url, allowed)
        ]

    @staticmethod
    def _is_official(url: str, allowed: tuple[str, ...]) -> bool:
        host = (urlparse(url).hostname or "").lower()
        return any(host == domain or host.endswith("." + domain) for domain in allowed)

    @staticmethod
    def _validate_node_quiz(
        generated, context: dict[str, Any], recent: set[str], sources: list[QuizSource]
    ) -> None:
        current = context["node"]["id"]
        allowed = {current} | {
            node["id"] for node in context.get("directPrerequisites", [])
        }
        coverage = [question.coverage_node_id for question in generated.questions]
        signatures = [question.question_signature for question in generated.questions]
        if len(generated.questions) != 5 or sum(q.points for q in generated.questions) != 100:
            raise InvalidGeneratedQuizError("路线节点测验必须恰好五题且总分为100")
        if any(question.points != 20 for question in generated.questions):
            raise InvalidGeneratedQuizError("路线节点测验每题必须为20分")
        if coverage.count(current) < 3 or not set(coverage) <= allowed:
            raise InvalidGeneratedQuizError("题目超出当前节点或直接前置范围")
        if sum(question.practical for question in generated.questions) < 3:
            raise InvalidGeneratedQuizError("高频实用题不足三题")
        node_by_source = {
            index: (
                source.locator.removeprefix("roadmap-node:")
                if source.source_type == "ROADMAP_CATALOG"
                else current
            )
            for index, source in enumerate(sources)
        }
        high_frequency_by_node = {
            node["id"]: set(node.get("highFrequency", []))
            for node in [context["node"], *context.get("directPrerequisites", [])]
        }
        for question in generated.questions:
            if not question.source_indexes or any(
                index < 0 or index >= len(sources) for index in question.source_indexes
            ):
                raise InvalidGeneratedQuizError("题目来源索引为空或越界")
            referenced_nodes = {node_by_source[index] for index in question.source_indexes}
            if question.coverage_node_id not in referenced_nodes:
                raise InvalidGeneratedQuizError("题目覆盖节点与目录来源不匹配")
            if question.practical and question.high_frequency_ref not in (
                high_frequency_by_node.get(question.coverage_node_id) or set()
            ):
                raise InvalidGeneratedQuizError("实用题缺少高频内容依据")
        if len(set(signatures)) != 5 or recent.intersection(signatures):
            raise InvalidGeneratedQuizError("题目签名与近期测验重复")


class RoadmapDiagnosticWorker:
    """把 Java 持久化的诊断任务转换成十道有目录来源的测验。"""

    def __init__(
        self,
        backend: Any,
        generator: Any,
        *,
        generator_factory: Callable[[str], Awaitable[Any]] | None = None,
        worker_id: str,
        model_name: str,
        job_kind: str = "diagnostic",
    ) -> None:
        self._backend = backend
        self._generator = generator
        self._generator_factory = generator_factory
        self._worker_id = worker_id
        self._model_name = model_name
        self._job_kind = job_kind

    async def process_once(self, worker_id: str | None = None) -> bool:
        worker_id = worker_id or self._worker_id
        claim = getattr(self._backend, f"claim_roadmap_{self._job_kind}_job")
        job = await claim(worker_id)
        if job is None:
            return False
        job_id = job["id"]
        lease_token = job["leaseToken"]
        try:
            sources = [
                QuizSource(
                    source_type="ROADMAP_CATALOG",
                    title=node["title"],
                    locator=f"roadmap-node:{node['nodeId']}",
                    snippet=f"{node['nodeCode']} / {node['title']}",
                )
                for node in job["nodeSnapshot"]
            ]
            generator = self._generator
            if self._generator_factory is not None:
                generator = await self._generator_factory(job["ownerId"])
            generated = await generator.generate_diagnostic_quiz(
                context=job, sources=sources
            )
            node_by_source = {
                index: source.locator.removeprefix("roadmap-node:")
                for index, source in enumerate(sources)
            }
            coverage = [question.coverage_node_id for question in generated.questions]
            expected_nodes = set(node_by_source.values())
            fallback = bool(job.get("insufficientQuestionFallback", False))
            if set(coverage) != expected_nodes or (not fallback and len(set(coverage)) != 10):
                raise ValueError("诊断题没有一对一覆盖快照节点")
            questions = []
            for question in generated.questions:
                if any(
                    node_by_source[index] != question.coverage_node_id
                    for index in question.source_indexes
                ):
                    raise ValueError("诊断题引用与覆盖节点不一致")
                payload = question.model_dump(
                    by_alias=True, mode="json", exclude={"source_indexes"}
                )
                payload["sources"] = [
                    sources[index].model_dump(
                        by_alias=True, mode="json", exclude_none=True
                    )
                    for index in question.source_indexes
                ]
                questions.append(payload)
            complete = getattr(
                self._backend, f"complete_roadmap_{self._job_kind}_job"
            )
            await complete(
                job_id,
                worker_id,
                lease_token,
                {
                    "title": generated.title,
                    "modelName": str(getattr(generator, "model_name", None) or self._model_name)[:100],
                    "questions": questions,
                },
            )
        except Exception as exc:
            try:
                fail = getattr(self._backend, f"fail_roadmap_{self._job_kind}_job")
                await fail(
                    job_id,
                    worker_id,
                    lease_token,
                    humanize_quiz_generation_error(exc),
                )
            except Exception:
                logger.warning("路线诊断失败回报被租约 fencing 拒绝", exc_info=True)
        return True


class RoadmapGraduationWorker(RoadmapDiagnosticWorker):
    """复用十题目录生成约束，处理已通过资格门槛的阶段毕业任务。"""

    def __init__(self, backend: Any, generator: Any, **kwargs: Any) -> None:
        super().__init__(backend, generator, job_kind="graduation", **kwargs)
