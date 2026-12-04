"""集中管理 AI 服务配置。

业务代码不直接调用 ``os.getenv``。统一的 Settings 对象可以完成类型校验，也能在
测试中被替换，从而避免测试依赖开发者电脑上的真实环境变量。
"""

from functools import lru_cache
from math import ceil
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """从环境变量和 ``ai-service/.env`` 加载运行配置。"""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "studypilot-ai"
    model_provider: Literal["deepseek"] = "deepseek"
    model_base_url: str = "https://api.deepseek.com"
    model_name: str = "deepseek-v4-flash"
    deepseek_api_key: SecretStr = SecretStr("")

    java_backend_base_url: str = "http://localhost:8081"
    agent_service_base_url: str = ""
    internal_service_token: SecretStr = SecretStr("")
    nightly_adjustment_interval_minutes: int = 15
    automation_worker_id: str = "studypilot-ai-automation-local"
    material_processing_interval_seconds: int = 10
    material_worker_id: str = "studypilot-ai-local"
    coding_evaluation_interval_seconds: int = 5
    coding_evaluation_worker_id: str = "studypilot-ai-coding-local"
    roadmap_quiz_interval_seconds: int = 5
    roadmap_quiz_worker_id: str = "studypilot-ai-roadmap-quiz-local"
    material_worker_concurrency: int = Field(default=4, ge=1)
    coding_worker_concurrency: int = Field(default=4, ge=1)
    roadmap_quiz_worker_concurrency: int = Field(default=4, ge=1)
    automation_worker_concurrency: int = Field(default=2, ge=1)
    worker_job_timeout_seconds: float = Field(default=120.0, gt=0, le=600)
    qdrant_url: str = ""
    qdrant_api_key: SecretStr = SecretStr("")
    qdrant_timeout_seconds: float = Field(default=10.0, gt=0)
    qdrant_path: str = "./data/qdrant"
    fastembed_cache_path: str = "./data/fastembed"
    tavily_api_key: SecretStr = SecretStr("")
    tavily_base_url: str = "https://api.tavily.com"
    agent_state_db_path: str = "./data/agent-state.sqlite3"
    langgraph_aes_key: SecretStr = SecretStr("")
    agent_worker_count: int = 1

    # Task 28 多步规划器：模型只提出计划，确定性策略层可随时关闭它并回落到降级层。
    agent_planner_enabled: bool = True
    # Java 门面调用 Python 的请求超时为 120 秒；规划器必须留出安全余量。
    agent_planner_timeout_seconds: float = 90.0
    agent_planner_min_confidence: float = 0.7
    agent_planner_max_steps: int = 8
    agent_planner_max_context_chars: int = 6_000

    # Task 29 持续 SSE：事件先持久化再发布；每个连接的待发送队列有上限，
    # 慢消费者只丢连接，重连后按 Last-Event-ID 续传。
    agent_event_stream_queue_size: int = 256
    agent_event_stream_heartbeat_seconds: float = 30.0

    @property
    def model_is_configured(self) -> bool:
        """只暴露是否配置 Key，不暴露 Key 的实际内容。"""

        return bool(self.deepseek_api_key.get_secret_value())


    @property
    def worker_job_lease_seconds(self) -> int:
        # Java accepts leases up to 600s. Keep the lease valid for the full attempt.
        return max(120, ceil(self.worker_job_timeout_seconds))


@lru_cache
def get_settings() -> Settings:
    """创建并缓存配置，避免每个 HTTP 请求都重新读取 ``.env``。"""

    return Settings()
