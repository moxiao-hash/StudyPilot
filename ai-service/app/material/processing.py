"""领取一个 Java 持久化任务并完成资料解析的应用服务。"""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass
from typing import Protocol

from app.material.chunking import MaterialChunker
from app.material.models import MaterialAnalysis
from app.material.parsers import MaterialParser, ScannedPdfError
from app.retrieval.models import IndexMaterial


@dataclass(frozen=True)
class ProcessingJob:
    job_id: str
    material_id: str
    owner_id: str
    title: str
    material_type: str
    category: str
    privacy_level: str
    source_url: str | None = None


class ProcessingBackend(Protocol):
    async def claim_material_job(
        self,
        worker_id: str,
        lease_seconds: int,
    ) -> ProcessingJob | None: ...

    async def download_material_content(self, material_id: str) -> bytes: ...

    async def complete_material_job(self, job_id: str, payload: dict) -> None: ...

    async def fail_material_job(
        self,
        job_id: str,
        worker_id: str,
        error: str,
    ) -> None: ...


class MaterialAnalysisService(Protocol):
    async def analyze(
        self,
        privacy_level: str,
        title: str,
        chunks: list,
    ) -> MaterialAnalysis: ...


class MaterialIndex(Protocol):
    def upsert(self, material: IndexMaterial, chunks: list) -> None: ...


class WebContentFetcher(Protocol):
    async def fetch(self, url: str) -> bytes: ...


class MaterialProcessingService:
    def __init__(
        self,
        backend: ProcessingBackend,
        analyzer: MaterialAnalysisService | None,
        *,
        analyzer_factory: (
            Callable[[str], Awaitable[MaterialAnalysisService]] | None
        ) = None,
        worker_id: str,
        lease_seconds: int = 120,
        parser: MaterialParser | None = None,
        chunker: MaterialChunker | None = None,
        index: MaterialIndex | None = None,
        web_fetcher: WebContentFetcher | None = None,
    ) -> None:
        self._backend = backend
        self._analyzer = analyzer
        self._analyzer_factory = analyzer_factory
        self._worker_id = worker_id
        self._lease_seconds = lease_seconds
        self._parser = parser or MaterialParser()
        self._chunker = chunker or MaterialChunker()
        self._index = index
        self._web_fetcher = web_fetcher

    async def process_once(self, worker_id: str | None = None) -> bool:
        worker_id = worker_id or self._worker_id
        job = await self._backend.claim_material_job(worker_id, self._lease_seconds)
        if job is None:
            return False
        try:
            if job.material_type == "WEB_PAGE":
                if self._web_fetcher is None or not job.source_url:
                    raise ValueError("网页资料缺少安全抓取器或来源 URL")
                content = await self._web_fetcher.fetch(job.source_url)
                parse_type = "TEXT"
            else:
                content = await self._backend.download_material_content(job.material_id)
                parse_type = job.material_type
            document = await asyncio.to_thread(self._parser.parse, parse_type, content)
            chunks = await asyncio.to_thread(self._chunker.split, document)
            analysis = await self._analyze(job, chunks)
            if self._index is not None:
                await asyncio.to_thread(
                    self._index.upsert,
                    IndexMaterial(
                        material_id=job.material_id,
                        owner_id=job.owner_id,
                        title=job.title,
                        category=job.category,
                        privacy_level=job.privacy_level,
                    ),
                    chunks,
                )
            await self._backend.complete_material_job(
                job.job_id,
                {
                    "workerId": worker_id,
                    "summary": analysis.summary,
                    "tags": list(analysis.tags),
                    "knowledgePoints": list(analysis.knowledge_points),
                    "warnings": list(analysis.warnings),
                    "contentReference": (
                        f"qdrant://{job.material_id}"
                        if self._index is not None
                        else f"material://{job.material_id}/chunks"
                    ),
                    "chunks": [asdict(chunk) for chunk in chunks],
                },
            )
        except ScannedPdfError:
            await self._backend.fail_material_job(
                job.job_id,
                worker_id,
                "PDF 没有可提取文本层，需要 OCR",
            )
        except Exception:
            await self._backend.fail_material_job(
                job.job_id,
                worker_id,
                "资料处理失败，请检查文件格式或稍后重试",
            )
        return True

    async def _analyze(self, job: ProcessingJob, chunks: list) -> MaterialAnalysis:
        # 隐私资料不需要也不允许解析云端凭据。
        if job.privacy_level in {"SENSITIVE", "LOCAL_ONLY"}:
            return MaterialAnalysis(
                warnings=("隐私资料未发送至云端模型，暂不生成 AI 摘要",)
            )
        analyzer = self._analyzer
        if self._analyzer_factory is not None:
            analyzer = await self._analyzer_factory(job.owner_id)
        if analyzer is None:
            raise RuntimeError("资料分析器未配置")
        return await analyzer.analyze(job.privacy_level, job.title, chunks)
