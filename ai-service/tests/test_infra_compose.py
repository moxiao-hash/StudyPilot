import re
from pathlib import Path

import yaml


def test_backend_receives_required_stable_credential_master_key() -> None:
    compose = (
        Path(__file__).resolve().parents[2] / "infra" / "docker-compose.yml"
    ).read_text()

    assert (
        "AI_CREDENTIAL_MASTER_KEY: "
        "${AI_CREDENTIAL_MASTER_KEY:?set AI_CREDENTIAL_MASTER_KEY in infra/.env}"
    ) in compose
    assert (
        "INTERNAL_SERVICE_TOKEN: "
        "${INTERNAL_SERVICE_TOKEN:?set INTERNAL_SERVICE_TOKEN in infra/.env}"
    ) in compose
    assert '"127.0.0.1:${BACKEND_PORT:-8081}:8081"' in compose
    assert "local-dev-internal-token" not in compose


def test_full_stack_is_private_persistent_and_health_checked() -> None:
    root = Path(__file__).resolve().parents[2]
    compose = (root / "infra" / "docker-compose.yml").read_text()

    for service in ("mysql:", "backend:", "qdrant:", "ai-service:", "web:", "prometheus:"):
        assert service in compose
    assert 'profiles: ["observability"]' in compose
    assert "JAVA_BACKEND_BASE_URL: http://backend:8081" in compose
    assert "AI_SERVICE_BASE_URL: http://ai-service:8000" in compose
    assert "AGENT_STATE_DB_PATH: /data/agent-state.sqlite3" in compose
    services = yaml.safe_load(compose)["services"]
    qdrant = services["qdrant"]
    assert qdrant["image"] == "qdrant/qdrant:v1.13.6"
    assert qdrant["volumes"] == ["studypilot-qdrant-data:/qdrant/storage"]
    assert "ports" not in qdrant
    assert "/readyz" in qdrant["healthcheck"]["test"][-1]
    assert services["ai-service"]["environment"]["QDRANT_URL"] == "http://qdrant:6333"
    assert services["ai-service"]["depends_on"]["qdrant"] == {"condition": "service_healthy"}
    assert "studypilot-agent-data:/data" in compose
    assert "studypilot-hf-cache:/home/studypilot/.cache/huggingface" in compose
    assert '"127.0.0.1:${WEB_PORT:-5173}:8080"' in compose
    assert "8000:8000" not in compose
    assert "condition: service_healthy" in compose


def test_container_and_nginx_contracts_do_not_expose_internal_api() -> None:
    root = Path(__file__).resolve().parents[2]
    ai_dockerfile = (root / "ai-service" / "Dockerfile").read_text()
    backend_dockerfile = (root / "backend" / "Dockerfile").read_text()
    web_dockerfile = (root / "web" / "Dockerfile").read_text()
    nginx = (root / "web" / "nginx.conf").read_text()

    assert "USER studypilot" in ai_dockerfile
    assert "--workers" in ai_dockerfile and '"1"' in ai_dockerfile
    assert "HEALTHCHECK" in ai_dockerfile
    assert "chown -R studypilot:studypilot /data" in ai_dockerfile
    assert "apk add --no-cache curl" in backend_dockerfile
    assert 'CMD ["curl", "--fail"' in backend_dockerfile
    runtime_stage = backend_dockerfile.split(
        "FROM eclipse-temurin:17-jre-alpine",
        1,
    )[1]
    assert "mkdir -p /app/data" in runtime_stage
    assert "chown -R studypilot:studypilot /app/data" in runtime_stage
    assert runtime_stage.index("mkdir -p /app/data") < runtime_stage.index("USER studypilot")
    assert runtime_stage.index(
        "chown -R studypilot:studypilot /app/data"
    ) < runtime_stage.index("USER studypilot")
    assert "FROM node:" in web_dockerfile
    assert "FROM nginxinc/nginx-unprivileged:" in web_dockerfile
    assert "location /api/" in nginx
    assert "proxy_pass http://backend:8081;" in nginx
    assert "proxy_read_timeout 130s;" in nginx
    assert "proxy_send_timeout 130s;" in nginx
    body_limit = re.search(r"client_max_body_size\s+(\d+)m;", nginx)
    assert body_limit is not None
    assert int(body_limit.group(1)) >= 20
    assert "try_files $uri $uri/ /index.html;" in nginx
    assert "location /internal" in nginx
    internal_block = nginx.split("location /internal", 1)[1].split("}", 1)[0]
    assert "return 404" in internal_block
    assert "ai-service" not in nginx
    assert "X-Request-ID" in nginx
    assert "add_header X-Request-ID" not in nginx
    assert "Content-Security-Policy" in nginx
    assert "frame-ancestors 'none'" in nginx
    assert "X-Content-Type-Options" in nginx
    assert "Referrer-Policy" in nginx


def test_compose_has_no_development_secret_defaults() -> None:
    root = Path(__file__).resolve().parents[2]
    compose = (root / "infra" / "docker-compose.yml").read_text()
    example = (root / "infra" / ".env.example").read_text()

    for name in (
        "MYSQL_PASSWORD",
        "MYSQL_ROOT_PASSWORD",
        "INTERNAL_SERVICE_TOKEN",
        "AI_CREDENTIAL_MASTER_KEY",
        "LANGGRAPH_AES_KEY",
    ):
        assert f"${{{name}:?" in compose
    for forbidden in (
        "studypilot-root",
        "local-dev-internal-token",
        "sk-",
        "tvly-",
    ):
        assert forbidden not in compose
        assert forbidden not in example


def test_compose_wires_java_agent_gateway_to_internal_ai_service() -> None:
    root = Path(__file__).resolve().parents[2]
    document = yaml.safe_load((root / "infra" / "docker-compose.yml").read_text())
    backend_environment = document["services"]["backend"]["environment"]

    assert (
        backend_environment["STUDYPILOT_AI_SERVICE_BASE_URL"]
        == "http://ai-service:8000"
    )
    assert backend_environment["SPRING_SERVLET_MULTIPART_MAX_FILE_SIZE"] == "20MB"
    assert backend_environment["SPRING_SERVLET_MULTIPART_MAX_REQUEST_SIZE"] == "25MB"
    web = document["services"]["web"]
    assert web["ports"] == ["127.0.0.1:${WEB_PORT:-5173}:8080"]
    assert document["services"]["ai-service"]["environment"][
        "FASTEMBED_CACHE_PATH"
    ] == "/cache/fastembed"
    assert "studypilot-fastembed-cache:/cache/fastembed" in document["services"][
        "ai-service"
    ]["volumes"]


def test_compose_backend_container_internal_port_and_published_port_aligned_to_8081() -> None:
    root = Path(__file__).resolve().parents[2]
    document = yaml.safe_load((root / "infra" / "docker-compose.yml").read_text())
    backend = document["services"]["backend"]
    assert backend["environment"]["SERVER_PORT"] == "8081"
    assert backend["ports"] == ["127.0.0.1:${BACKEND_PORT:-8081}:8081"]
    assert "http://127.0.0.1:8081/actuator/health" in backend["healthcheck"]["test"]
    assert document["services"]["ai-service"]["environment"]["JAVA_BACKEND_BASE_URL"] == "http://backend:8081"
    backend_dockerfile = (root / "backend" / "Dockerfile").read_text()
    assert "EXPOSE 8081" in backend_dockerfile
    assert "http://127.0.0.1:8081/actuator/health" in backend_dockerfile
    nginx = (root / "web" / "nginx.conf").read_text()
    assert "proxy_pass http://backend:8081;" in nginx

