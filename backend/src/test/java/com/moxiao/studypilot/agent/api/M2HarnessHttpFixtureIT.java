package com.moxiao.studypilot.agent.api;

import com.moxiao.studypilot.course.application.CourseCatalogImporter;
import com.moxiao.studypilot.roadmap.application.RoadmapCatalogImporter;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.web.server.LocalServerPort;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.ObjectMapper;
import tools.jackson.databind.node.ObjectNode;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;
import java.time.LocalDate;
import java.util.Set;
import java.util.UUID;
import java.util.concurrent.TimeUnit;

import static org.assertj.core.api.Assertions.assertThat;

/**
 * M2-J2：真实 Spring 随机回环 HTTP + 隔离 H2 + 真实鉴权合成用户的测试夹具。
 *
 * <p>本类命名以 {@code IT} 结尾，surefire 默认包含规则不会自动执行，必须显式
 * {@code -Dtest=M2HarnessHttpFixtureIT} 触发。它是隔离测试夹具，不是完整 Harness 链路，
 * 也不冒充 ZCode 的产品驱动。</p>
 *
 * <p>R-J2-1：显式复用生产 {@code non_null} 序列化，并断言真实 wire：{@code action}
 * 字段缺失、Bob 的 {@code data} 字段存在且为 null、空任务为数组。</p>
 *
 * <p>R-J2-2：子进程输出由独立守护线程有界排空；超时先终止本测试子进程树再有界回收；
 * 驱动/解释器必须是项目内绝对路径；凭据泄露只以布尔结果断言，失败信息不含任何原文。</p>
 *
 * <p>凭据只在 JVM 内与 Python 子进程的 stdin 中存在；不写入命令行参数、环境变量、
 * 日志、报告或任何持久文件。本类不输出交接 JSON。</p>
 */
@SpringBootTest(
        webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT,
        properties = {
                // 隔离内存 H2（MySQL 模式），禁用 Flyway 与外部数据库连接
                "spring.datasource.url=jdbc:h2:mem:m2j2fixture;MODE=MySQL;DB_CLOSE_DELAY=-1;DB_CLOSE_ON_EXIT=FALSE",
                "spring.datasource.username=sa",
                "spring.datasource.password=",
                "spring.jpa.hibernate.ddl-auto=create-drop",
                "spring.flyway.enabled=false",
                // 仅监听回环地址，不暴露到其他网卡
                "server.address=127.0.0.1",
                // R-J2-1：与生产 application.properties 一致的 non_null 序列化
                "spring.jackson.default-property-inclusion=non_null"
        }
)
class M2HarnessHttpFixtureIT {

    private static final Set<Integer> FORBIDDEN_PORTS = Set.of(8080, 8081, 8116, 5186);
    private static final Set<String> EXPECTED_TOOLS = Boolean.getBoolean("studypilot.harness.m3")
            ? Set.of("roadmap.current.get", "roadmap.node.get", "learning.tasks.list",
                    "assessment.mastery.list", "schedule.today.get", "schedule.unfinished.get",
                    "settings.learning.get", "learning.context.get", "assessment.wrong_questions.summary")
            : Set.of("roadmap.current.get", "roadmap.node.get",
                    "learning.tasks.list", "assessment.mastery.list");
    private static final String PROTOCOL = "m2-http-fixture-v1";
    private static final Duration PROCESS_TIMEOUT = Duration.ofSeconds(90);
    private static final Duration DRAIN_TIMEOUT = Duration.ofSeconds(10);
    private static final Duration KILL_TIMEOUT = Duration.ofSeconds(10);
    private static final int MAX_CAPTURE_BYTES = 64 * 1024;

    @LocalServerPort
    int port;

    @Autowired
    ObjectMapper objectMapper;

    @Autowired
    CourseCatalogImporter courseImporter;

    @Autowired
    RoadmapCatalogImporter roadmapImporter;

    @Test
    void realHttpFixtureHandsOffSyntheticUsersToPythonProbe() throws Exception {
        assertIsolatedLoopbackPort(port);
        String baseUrl = "http://127.0.0.1:" + port;
        HttpClient http = HttpClient.newBuilder()
                .connectTimeout(Duration.ofSeconds(10))
                .build();

        // 1) 未携带 Bearer：三个入口都必须 401
        assertThat(get(http, baseUrl + "/api/harness/business/identity", null).statusCode())
                .isEqualTo(401);
        assertThat(get(http, baseUrl + "/api/harness/business/tools", null).statusCode())
                .isEqualTo(401);
        assertThat(invoke(http, baseUrl, "roadmap.current.get", null, "{}").statusCode())
                .isEqualTo(401);

        // 2) 真实 HTTP 注册两个随机合成用户
        JsonNode alice = register(http, baseUrl);
        JsonNode bob = register(http, baseUrl);
        String aliceToken = alice.get("accessToken").asText();
        String bobToken = bob.get("accessToken").asText();
        String alicePrincipalId = alice.get("user").get("id").asText();
        String bobPrincipalId = bob.get("user").get("id").asText();
        assertThat(alicePrincipalId).isNotEqualTo(bobPrincipalId);

        // 3) 身份来源必须是真实 principal
        JsonNode aliceIdentity = expectOk(get(http, baseUrl + "/api/harness/business/identity", aliceToken));
        String aliceOwnerId = aliceIdentity.get("ownerId").asText();
        assertThat(aliceOwnerId).isEqualTo(alicePrincipalId);
        assertThat(aliceIdentity.get("allowedTools").size()).isEqualTo(EXPECTED_TOOLS.size());
        JsonNode bobIdentity = expectOk(get(http, baseUrl + "/api/harness/business/identity", bobToken));
        assertThat(bobIdentity.get("ownerId").asText()).isEqualTo(bobPrincipalId);
        assertThat(bobIdentity.get("ownerId").asText()).isNotEqualTo(aliceOwnerId);

        // 4) 工具目录恰好是四个 READ 工具
        JsonNode catalog = expectOk(get(http, baseUrl + "/api/harness/business/tools", aliceToken));
        assertThat(catalog.size()).isEqualTo(EXPECTED_TOOLS.size());
        for (JsonNode tool : catalog) {
            assertThat(EXPECTED_TOOLS).contains(tool.get("name").asText());
            assertThat(tool.get("effect").asText()).isEqualTo("READ");
        }

        // 5) Alice 合成路线与动态节点
        courseImporter.importCatalog();
        roadmapImporter.importCatalog();
        HttpResponse<String> enrollment = post(
                http, baseUrl + "/api/roadmap-enrollments", aliceToken,
                "{\"roadmapCode\":\"studypilot-java-ai\",\"templateVersion\":2}");
        assertThat(enrollment.statusCode()).isEqualTo(201);

        JsonNode roadmap = invokeJson(http, baseUrl, "roadmap.current.get", aliceToken, "{}");
        assertProductionEnvelope(roadmap);
        JsonNode roadmapData = roadmap.get("data");
        assertThat(roadmapData).isNotNull();
        assertThat(roadmapData.isNull()).isFalse();
        String nodeId = roadmapData.get("stages").get(0).get("nodes").get(0).get("id").asText();
        assertThat(nodeId).isNotBlank();

        JsonNode nodeArgs = objectMapper.createObjectNode().put("nodeId", nodeId);
        String nodeArgsJson = objectMapper.writeValueAsString(nodeArgs);
        JsonNode node = invokeJson(http, baseUrl, "roadmap.node.get", aliceToken, nodeArgsJson);
        assertProductionEnvelope(node);
        assertThat(node.get("data").get("id").asText()).isEqualTo(nodeId);

        // 6) Bob 与 Alice 严格隔离；生产 non_null 下 data 字段仍存在且为 null
        JsonNode bobRoadmap = invokeJson(http, baseUrl, "roadmap.current.get", bobToken, "{}");
        assertProductionEnvelope(bobRoadmap);
        assertThat(bobRoadmap.has("data")).isTrue();
        assertThat(bobRoadmap.get("data").isNull()).isTrue();
        assertThat(invoke(http, baseUrl, "roadmap.node.get", bobToken, nodeArgsJson).statusCode())
                .isEqualTo(404);

        // 7) Alice 合成任务；四 READ 工具真实可调用，Bob 空任务为数组
        seedConfirmedPlanTask(http, baseUrl, aliceToken, aliceOwnerId, LocalDate.now());
        JsonNode aliceTasks = invokeJson(http, baseUrl, "learning.tasks.list", aliceToken, "{}");
        assertProductionEnvelope(aliceTasks);
        assertThat(aliceTasks.get("data").size()).isGreaterThanOrEqualTo(1);
        JsonNode bobTasks = invokeJson(http, baseUrl, "learning.tasks.list", bobToken, "{}");
        assertProductionEnvelope(bobTasks);
        assertThat(bobTasks.get("data").isArray()).isTrue();
        assertThat(bobTasks.get("data").size()).isZero();
        JsonNode mastery = invokeJson(http, baseUrl, "assessment.mastery.list", aliceToken, "{}");
        assertProductionEnvelope(mastery);
        assertThat(mastery.get("data").isArray()).isTrue();

        // 8) stdin 交接 Python 独立探针（不经 CLI 参数/环境/日志传凭据）
        ObjectNode payload = objectMapper.createObjectNode();
        payload.put("protocol", PROTOCOL);
        payload.put("baseUrl", baseUrl);
        payload.putObject("alice").put("token", aliceToken).put("ownerId", aliceOwnerId);
        payload.putObject("bob").put("token", bobToken).put("ownerId", bobPrincipalId);
        payload.putObject("expected").put("nodeId", nodeId);

        Path driver = requireProjectFile(
                requireConfig("studypilot.harness.pythonDriver", "STUDYPILOT_HARNESS_PYTHON_DRIVER"),
                "python driver");
        Path executable = requireProjectExecutable(
                requireConfig("studypilot.harness.pythonExecutable", "STUDYPILOT_HARNESS_PYTHON_EXECUTABLE"),
                "python executable");
        runProbe(driver, executable, objectMapper.writeValueAsString(payload), aliceToken, bobToken);
        if (Boolean.getBoolean("studypilot.harness.task-actions-enabled")) {
            JsonNode after = invokeJson(http, baseUrl, "learning.tasks.list", aliceToken, "{}").get("data").get(0);
            assertThat(after.get("status").asText()).isEqualTo("COMPLETED");
            assertThat(after.get("version").asInt()).isEqualTo(aliceTasks.get("data").get(0).get("version").asInt() + 1);
        }

    }

    /**
     * R-J2-2：证明泄露检测本身不会把 sentinel 原文写进失败报告。
     * 仅使用项目内夹具脚本，不接触真实凭据。
     */
    @Test
    void leakReportNeverEchoesSyntheticSentinel() throws Exception {
        String sentinel = "M2J2-SENTINEL-" + UUID.randomUUID();
        Path executable = requireProjectExecutable(
                requireConfig("studypilot.harness.pythonExecutable", "STUDYPILOT_HARNESS_PYTHON_EXECUTABLE"),
                "python executable");
        Path leakProbe = Path.of("src/test/fixtures/m2_j2_leak_probe.py")
                .toAbsolutePath().normalize();
        assertThat(Files.isRegularFile(leakProbe)).isTrue();

        AssertionError failure = null;
        try {
            runProbe(leakProbe, executable, "{\"sentinel\":\"probe\"}", sentinel);
        } catch (AssertionError caught) {
            failure = caught;
        }
        assertThat(failure).as("泄露探针必须导致测试失败").isNotNull();

        StringBuilder rendered = new StringBuilder(String.valueOf(failure.getMessage()));
        for (StackTraceElement element : failure.getStackTrace()) {
            rendered.append('\n').append(element);
        }
        boolean containsSentinel = rendered.toString().contains(sentinel);
        assertThat(containsSentinel).as("失败报告不得包含 sentinel 原文").isFalse();
    }

    /**
     * 生产 non_null wire 事实：action 字段缺失（Java null 被省略），data 字段始终存在
     * （JsonNode null/数组仍序列化），基础字段保持。
     */
    private void assertProductionEnvelope(JsonNode envelope) {
        assertThat(envelope.has("action")).as("non_null 下 action 字段必须缺失").isFalse();
        assertThat(envelope.has("data")).as("data 字段必须存在").isTrue();
        assertThat(envelope.has("toolName")).isTrue();
        assertThat(envelope.has("toolVersion")).isTrue();
        assertThat(envelope.has("truncated")).isTrue();
    }

    // ------------------------------------------------------------------
    // Python 子进程交接
    // ------------------------------------------------------------------

    private void runProbe(Path driverPath, Path executablePath, String stdinJson, String... secrets)
            throws Exception {
        ProcessBuilder builder = new ProcessBuilder(executablePath.toString(), driverPath.toString());
        builder.redirectErrorStream(false);
        // 不向环境注入凭据；凭据只走 stdin
        Process process = builder.start();
        // R-J2-2：守护线程有界排空，避免子进程写满管道而阻塞
        StreamDrain stdout = StreamDrain.start(process.getInputStream());
        StreamDrain stderr = StreamDrain.start(process.getErrorStream());
        try {
            try (var input = process.getOutputStream()) {
                input.write(stdinJson.getBytes(StandardCharsets.UTF_8));
                input.flush();
            } // 关闭 stdin，通知驱动输入结束

            boolean finished = process.waitFor(PROCESS_TIMEOUT.toSeconds(), TimeUnit.SECONDS);
            if (!finished) {
                // 超时：先终止整个测试子进程树，再有界回收输出
                terminateProcessTree(process);
                stdout.await(DRAIN_TIMEOUT);
                stderr.await(DRAIN_TIMEOUT);
                throw new AssertionError("python probe 超时（未在 "
                        + PROCESS_TIMEOUT.toSeconds() + "s 内退出）");
            }
            stdout.await(DRAIN_TIMEOUT);
            stderr.await(DRAIN_TIMEOUT);

            String out = stdout.text();
            String err = stderr.text();

            // 只断言布尔泄露结果，避免 AssertJ 把原文写入日志
            boolean stdoutLeak = containsAny(out, secrets);
            assertThat(stdoutLeak).as("stdout 不得泄露凭据").isFalse();
            boolean stderrLeak = containsAny(err, secrets);
            assertThat(stderrLeak).as("stderr 不得泄露凭据").isFalse();

            assertThat(process.exitValue())
                    .as("python probe 必须退出 0；stderr=%s", redact(err, secrets))
                    .isZero();

            JsonNode summary = objectMapper.readTree(out);
            assertThat(summary.get("status")).as("probe 摘要必须给出 status").isNotNull();
            assertThat(summary.get("status").asText()).isEqualTo("ok");
        } finally {
            if (process.isAlive()) {
                terminateProcessTree(process);
            }
        }
    }

    private static void terminateProcessTree(Process process) {
        // 先终止后代，再终止本进程，避免遗留子进程
        process.descendants().forEach(ProcessHandle::destroyForcibly);
        process.destroyForcibly();
        try {
            process.waitFor(KILL_TIMEOUT.toSeconds(), TimeUnit.SECONDS);
        } catch (InterruptedException interrupted) {
            Thread.currentThread().interrupt();
        }
    }

    private static boolean containsAny(String text, String... secrets) {
        if (text == null || text.isEmpty()) {
            return false;
        }
        for (String secret : secrets) {
            if (secret != null && !secret.isBlank() && text.contains(secret)) {
                return true;
            }
        }
        return false;
    }

    private static String redact(String text, String... secrets) {
        String safe = text == null ? "" : text;
        for (String secret : secrets) {
            if (secret != null && !secret.isBlank()) {
                safe = safe.replace(secret, "***");
            }
        }
        return safe;
    }

    private String requireConfig(String systemProperty, String envFallback) {
        String value = System.getProperty(systemProperty);
        if (value == null || value.isBlank()) {
            // 兜底：部分 CI 只注入环境变量；系统属性优先级更高
            value = System.getenv(envFallback);
        }
        if (value == null || value.isBlank()) {
            throw new AssertionError("缺少配置系统属性 " + systemProperty
                    + "（必须显式传入项目内绝对路径，禁止跳过）");
        }
        return value;
    }

    /** R-J2-2：必须是绝对路径且位于 StudyPilot 项目根内，防止执行项目外任意路径。 */
    private Path requireProjectFile(String rawValue, String label) {
        Path normalized = requireProjectPath(rawValue, label);
        if (!Files.isRegularFile(normalized)) {
            throw new AssertionError(label + " 必须是项目内常规文件");
        }
        return normalized;
    }

    private Path requireProjectExecutable(String rawValue, String label) {
        Path normalized = requireProjectPath(rawValue, label);
        if (!Files.isExecutable(normalized)) {
            throw new AssertionError(label + " 必须是项目内可执行文件");
        }
        return normalized;
    }

    private Path requireProjectPath(String rawValue, String label) {
        Path path = Path.of(rawValue);
        if (!path.isAbsolute()) {
            throw new AssertionError(label + " 必须是项目内绝对路径（拒绝相对路径）");
        }
        Path normalized = path.normalize();
        Path root = projectRoot();
        Path checkout = Path.of("").toAbsolutePath().normalize().getParent();
        if (!normalized.startsWith(root) && !normalized.startsWith(checkout)) {
            throw new AssertionError(label + " 必须位于 StudyPilot 项目内");
        }
        return normalized;
    }

    /** 以 StudyPilot 根下的 .worktrees 目录作为项目根标记；找不到则失败关闭。 */
    private Path projectRoot() {
        Path current = Path.of("").toAbsolutePath().normalize();
        while (current != null) {
            if (Files.isDirectory(current.resolve(".worktrees"))) {
                return current;
            }
            current = current.getParent();
        }
        Path checkout = Path.of("").toAbsolutePath().normalize().getParent();
        Path marker = checkout.resolve(".git");
        try {
            if (Files.isRegularFile(marker)) {
                String pointer = Files.readString(marker).strip();
                if (pointer.startsWith("gitdir: ")) {
                    Path metadata = checkout.resolve(pointer.substring(8)).normalize();
                    Path common = metadata.resolve(Files.readString(metadata.resolve("commondir")).strip()).normalize();
                    Path root = common.getParent();
                    if (Files.isDirectory(root.resolve(".worktrees"))) return root;
                }
            }
        } catch (IOException error) {
            throw new AssertionError("无法验证 StudyPilot 工作树", error);
        }
        throw new AssertionError("无法确定 StudyPilot 项目根目录（缺少 .worktrees 标记）");
    }

    /** 有界排空的守护线程：持续读取避免阻塞，只保留上限内字节。 */
    private static final class StreamDrain implements Runnable {

        private final InputStream stream;
        private final ByteArrayOutputStream captured = new ByteArrayOutputStream();
        private final Thread thread;

        private StreamDrain(InputStream stream) {
            this.stream = stream;
            this.thread = new Thread(this, "m2j2-probe-drain");
            this.thread.setDaemon(true);
        }

        static StreamDrain start(InputStream stream) {
            StreamDrain drain = new StreamDrain(stream);
            drain.thread.start();
            return drain;
        }

        @Override
        public void run() {
            byte[] chunk = new byte[4096];
            try {
                int read;
                while ((read = stream.read(chunk)) != -1) {
                    append(chunk, read);
                }
            } catch (IOException ignored) {
                // 进程被终止导致流关闭；保留已采集内容
            }
        }

        private synchronized void append(byte[] chunk, int read) {
            int room = MAX_CAPTURE_BYTES - captured.size();
            if (room <= 0) {
                return;
            }
            captured.write(chunk, 0, Math.min(room, read));
        }

        void await(Duration timeout) {
            try {
                thread.join(timeout.toMillis());
            } catch (InterruptedException interrupted) {
                Thread.currentThread().interrupt();
            }
        }

        synchronized String text() {
            return captured.toString(StandardCharsets.UTF_8);
        }
    }

    // ------------------------------------------------------------------
    // HTTP 辅助
    // ------------------------------------------------------------------

    private void assertIsolatedLoopbackPort(int actualPort) {
        if (actualPort <= 0) {
            throw new IllegalStateException("随机端口无效: " + actualPort);
        }
        if (FORBIDDEN_PORTS.contains(actualPort)) {
            throw new IllegalStateException("随机端口命中保留端口，拒绝运行: " + actualPort);
        }
    }

    private HttpResponse<String> get(HttpClient http, String url, String token) throws Exception {
        HttpRequest.Builder builder = HttpRequest.newBuilder(URI.create(url))
                .timeout(Duration.ofSeconds(20))
                .GET();
        if (token != null) {
            builder.header("Authorization", "Bearer " + token);
        }
        return http.send(builder.build(), HttpResponse.BodyHandlers.ofString());
    }

    private HttpResponse<String> post(
            HttpClient http, String url, String token, String json
    ) throws Exception {
        HttpRequest.Builder builder = HttpRequest.newBuilder(URI.create(url))
                .timeout(Duration.ofSeconds(20))
                .header("Content-Type", "application/json")
                .POST(HttpRequest.BodyPublishers.ofString(json));
        if (token != null) {
            builder.header("Authorization", "Bearer " + token);
        }
        return http.send(builder.build(), HttpResponse.BodyHandlers.ofString());
    }

    private HttpResponse<String> invoke(
            HttpClient http, String baseUrl, String toolName,
            String token, String argumentsJson
    ) throws Exception {
        ObjectNode body = objectMapper.createObjectNode();
        body.set("arguments", objectMapper.readTree(argumentsJson));
        return post(http, baseUrl + "/api/harness/business/tools/" + toolName + "/invoke",
                token, objectMapper.writeValueAsString(body));
    }

    private JsonNode invokeJson(
            HttpClient http, String baseUrl, String toolName,
            String token, String argumentsJson
    ) throws Exception {
        HttpResponse<String> response = invoke(http, baseUrl, toolName, token, argumentsJson);
        assertThat(response.statusCode())
                .as("工具 %s 必须返回 200", toolName)
                .isEqualTo(200);
        return objectMapper.readTree(response.body());
    }

    private JsonNode expectOk(HttpResponse<String> response) {
        assertThat(response.statusCode()).isEqualTo(200);
        return objectMapper.readTree(response.body());
    }

    private JsonNode register(HttpClient http, String baseUrl) throws Exception {
        ObjectNode body = objectMapper.createObjectNode();
        body.put("email", "m2j2-" + UUID.randomUUID() + "@example.com");
        body.put("password", "Password123!");
        body.put("displayName", "M2-J2 fixture user");
        HttpResponse<String> response =
                post(http, baseUrl + "/api/auth/register", null, objectMapper.writeValueAsString(body));
        assertThat(response.statusCode()).isEqualTo(201);
        return objectMapper.readTree(response.body());
    }

    private void seedConfirmedPlanTask(
            HttpClient http, String baseUrl, String token, String ownerId, LocalDate date
    ) throws Exception {
        ObjectNode goal = objectMapper.createObjectNode();
        goal.put("title", "M2-J2 fixture goal");
        goal.put("targetDate", date.plusDays(30).toString());
        goal.put("weeklyStudyHours", 10);
        HttpResponse<String> goalResponse =
                post(http, baseUrl + "/api/learning-goals", token, objectMapper.writeValueAsString(goal));
        assertThat(goalResponse.statusCode()).isEqualTo(201);
        String goalId = objectMapper.readTree(goalResponse.body()).get("id").asText();

        ObjectNode plan = objectMapper.createObjectNode();
        plan.put("ownerId", ownerId);
        plan.put("goalId", goalId);
        plan.put("idempotencyKey", "m2j2-fixture-" + UUID.randomUUID());
        plan.put("title", "M2-J2 fixture plan");
        plan.put("startDate", date.toString());
        plan.put("endDate", date.plusDays(1).toString());
        ObjectNode task = objectMapper.createObjectNode();
        task.put("title", "M2-J2 fixture task");
        task.put("scheduledDate", date.toString());
        task.put("estimatedMinutes", 30);
        plan.putArray("tasks").add(task);

        HttpRequest.Builder builder = HttpRequest.newBuilder(
                        URI.create(baseUrl + "/internal/confirmed-learning-plans"))
                .timeout(Duration.ofSeconds(20))
                .header("Content-Type", "application/json")
                .header("X-Internal-Service-Token", "test-internal-token")
                .POST(HttpRequest.BodyPublishers.ofString(objectMapper.writeValueAsString(plan)));
        HttpResponse<String> planResponse =
                http.send(builder.build(), HttpResponse.BodyHandlers.ofString());
        assertThat(planResponse.statusCode()).isEqualTo(201);
    }
}
