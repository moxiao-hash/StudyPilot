package com.moxiao.studypilot.roadmap.application;

import com.moxiao.studypilot.shared.jobs.JobClaimMetrics;
import com.moxiao.studypilot.assessment.infrastructure.QuizAttemptJpaRepository;
import com.moxiao.studypilot.assessment.infrastructure.QuizEntity;
import com.moxiao.studypilot.assessment.infrastructure.QuizJpaRepository;
import com.moxiao.studypilot.assessment.infrastructure.QuestionJpaRepository;
import com.moxiao.studypilot.assessment.api.CreateQuizRequest;
import com.moxiao.studypilot.assessment.application.QuizService;
import com.moxiao.studypilot.roadmap.api.CompleteRoadmapQuizJobRequest;
import com.moxiao.studypilot.roadmap.api.CreateRoadmapNodeCheckInRequest;
import com.moxiao.studypilot.roadmap.api.RoadmapNodeCheckInResponse;
import com.moxiao.studypilot.roadmap.api.RetryRoadmapQuizRequest;
import com.moxiao.studypilot.roadmap.api.RoadmapNodeQuizResponse;
import com.moxiao.studypilot.roadmap.api.RoadmapQuizGenerationResponse;
import com.moxiao.studypilot.roadmap.api.RoadmapQuizJobPayload;
import com.moxiao.studypilot.roadmap.api.RoadmapQuizContextResponse;
import com.moxiao.studypilot.roadmap.domain.AvailabilityStatus;
import com.moxiao.studypilot.roadmap.domain.RoadmapQuizGenerationStatus;
import com.moxiao.studypilot.roadmap.domain.RoadmapQuizPurpose;
import com.moxiao.studypilot.roadmap.domain.QuizStatus;
import com.moxiao.studypilot.roadmap.infrastructure.RoadmapNodeCheckInEntity;
import com.moxiao.studypilot.roadmap.infrastructure.RoadmapNodeCheckInJpaRepository;
import com.moxiao.studypilot.roadmap.infrastructure.RoadmapNodeEntity;
import com.moxiao.studypilot.roadmap.infrastructure.RoadmapNodeJpaRepository;
import com.moxiao.studypilot.roadmap.infrastructure.RoadmapNodePrerequisiteJpaRepository;
import com.moxiao.studypilot.roadmap.infrastructure.RoadmapQuizGenerationJobEntity;
import com.moxiao.studypilot.roadmap.infrastructure.RoadmapQuizGenerationJobJpaRepository;
import com.moxiao.studypilot.roadmap.infrastructure.UserRoadmapEntity;
import com.moxiao.studypilot.roadmap.infrastructure.UserRoadmapJpaRepository;
import com.moxiao.studypilot.roadmap.infrastructure.UserRoadmapNodeEntity;
import com.moxiao.studypilot.roadmap.infrastructure.UserRoadmapNodeJpaRepository;
import com.moxiao.studypilot.shared.error.ConflictException;
import com.moxiao.studypilot.shared.error.ResourceNotFoundException;
import org.springframework.data.domain.PageRequest;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.time.Instant;
import java.util.List;
import java.util.ArrayList;
import java.util.UUID;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.ObjectMapper;

@Service
public class RoadmapLearningLoopService {
    private static final String CURRENT = "CURRENT";

    private final UserRoadmapJpaRepository enrollmentRepository;
    private final UserRoadmapNodeJpaRepository stateRepository;
    private final RoadmapNodeCheckInJpaRepository checkInRepository;
    private final RoadmapQuizGenerationJobJpaRepository jobRepository;
    private final QuizJpaRepository quizRepository;
    private final RoadmapQuizLeaseReaper leaseReaper;
    private final RoadmapNodeJpaRepository nodeRepository;
    private final RoadmapNodePrerequisiteJpaRepository prerequisiteRepository;
    private final QuestionJpaRepository questionRepository;
    private final ObjectMapper objectMapper;
    private final QuizService quizService;
    private final RoadmapScheduleRefreshService scheduleRefreshService;
    private final QuizAttemptJpaRepository attemptRepository;

    private final JobClaimMetrics claimMetrics;

    public RoadmapLearningLoopService(
            JobClaimMetrics claimMetrics,
            UserRoadmapJpaRepository enrollmentRepository,
            UserRoadmapNodeJpaRepository stateRepository,
            RoadmapNodeCheckInJpaRepository checkInRepository,
            RoadmapQuizGenerationJobJpaRepository jobRepository,
            QuizJpaRepository quizRepository,
            RoadmapQuizLeaseReaper leaseReaper,
            RoadmapNodeJpaRepository nodeRepository,
            RoadmapNodePrerequisiteJpaRepository prerequisiteRepository,
            QuestionJpaRepository questionRepository,
            ObjectMapper objectMapper,
            QuizService quizService,
            RoadmapScheduleRefreshService scheduleRefreshService,
            QuizAttemptJpaRepository attemptRepository
    ) {
        this.claimMetrics = claimMetrics;
        this.enrollmentRepository = enrollmentRepository;
        this.stateRepository = stateRepository;
        this.checkInRepository = checkInRepository;
        this.jobRepository = jobRepository;
        this.quizRepository = quizRepository;
        this.leaseReaper = leaseReaper;
        this.nodeRepository = nodeRepository;
        this.prerequisiteRepository = prerequisiteRepository;
        this.questionRepository = questionRepository;
        this.objectMapper = objectMapper;
        this.quizService = quizService;
        this.scheduleRefreshService = scheduleRefreshService;
        this.attemptRepository = attemptRepository;
    }

    @Transactional
    public RoadmapNodeCheckInResponse checkIn(
            String ownerId,
            String nodeId,
            CreateRoadmapNodeCheckInRequest request
    ) {
        String summary = request.summary().trim();
        if (summary.length() < 10 || summary.length() > 2000) {
            throw new IllegalArgumentException("打卡总结去除首尾空白后必须为 10 到 2000 字符");
        }
        UserRoadmapEntity enrollment = currentEnrollmentForUpdate(ownerId);
        UserRoadmapNodeEntity state = currentNodeForUpdate(enrollment.getId(), nodeId);
        RoadmapNodeCheckInEntity existing = checkInRepository
                .findByUserRoadmapNodeId(state.getId()).orElse(null);
        if (existing != null) {
            if (!existing.getIdempotencyKey().equals(request.idempotencyKey())
                    || !existing.getSummary().equals(summary)) {
                throw new ConflictException("该路线节点已经提交过不同的打卡内容");
            }
            return response(existing);
        }
        checkInRepository.findByOwnerIdAndIdempotencyKey(ownerId, request.idempotencyKey())
                .ifPresent(ignored -> {
                    throw new ConflictException("打卡幂等键已用于其他请求");
                });
        if (state.getAvailabilityStatus() != AvailabilityStatus.AVAILABLE) {
            throw new ConflictException("完成前置节点后才能提交打卡");
        }

        Instant now = Instant.now();
        RoadmapNodeCheckInEntity checkIn = checkInRepository.save(new RoadmapNodeCheckInEntity(
                UUID.randomUUID().toString(), ownerId, enrollment.getId(), state.getId(), nodeId,
                summary, request.idempotencyKey(), now));
        RoadmapQuizGenerationJobEntity job = jobRepository.save(
                new RoadmapQuizGenerationJobEntity(
                        UUID.randomUUID().toString(), ownerId, enrollment.getId(), state.getId(),
                        nodeId, checkIn.getId(), RoadmapQuizPurpose.NODE, 0, now));
        state.submitCheckInAndQueueQuiz(now);
        scheduleRefreshService.markStarted(ownerId, state.getId(), now);
        return RoadmapNodeCheckInResponse.from(checkIn, job);
    }

    @Transactional(readOnly = true)
    public List<RoadmapNodeCheckInResponse> checkIns(String ownerId, String nodeId) {
        UserRoadmapEntity enrollment = enrollmentRepository
                .findByOwnerIdAndActiveSlot(ownerId, CURRENT)
                .orElseThrow(() -> new ResourceNotFoundException("当前学习路线不存在"));
        UserRoadmapNodeEntity state = stateRepository
                .findByUserRoadmapIdAndNodeId(enrollment.getId(), nodeId)
                .orElseThrow(() -> new ResourceNotFoundException("路线节点不存在"));
        return checkInRepository
                .findAllByOwnerIdAndUserRoadmapNodeIdOrderByCreatedAtDesc(ownerId, state.getId())
                .stream().map(this::response).toList();
    }

    @Transactional
    public RoadmapQuizGenerationResponse quickVerification(
            String ownerId, String nodeId, RetryRoadmapQuizRequest request
    ) {
        UserRoadmapEntity enrollment = currentEnrollmentForUpdate(ownerId);
        UserRoadmapNodeEntity state = currentNodeForUpdate(enrollment.getId(), nodeId);
        RoadmapQuizGenerationJobEntity replay = jobRepository
                .findByOwnerIdAndUserRoadmapNodeIdAndRetryIdempotencyKey(
                        ownerId, state.getId(), request.idempotencyKey()).orElse(null);
        if (replay != null) {
            return RoadmapQuizGenerationResponse.from(replay);
        }
        try {
            state.queueQuickVerification(Instant.now());
        } catch (IllegalStateException exception) {
            throw new ConflictException(exception.getMessage());
        }
        Instant now = Instant.now();
        RoadmapQuizGenerationJobEntity job = jobRepository.save(
                new RoadmapQuizGenerationJobEntity(
                        UUID.randomUUID().toString(), ownerId, enrollment.getId(), state.getId(),
                        nodeId, null, RoadmapQuizPurpose.NODE, 0,
                        request.idempotencyKey(), now));
        scheduleRefreshService.markStarted(ownerId, state.getId(), now);
        return RoadmapQuizGenerationResponse.from(job);
    }

    @Transactional(readOnly = true)
    public RoadmapNodeQuizResponse quiz(String ownerId, String nodeId) {
        UserRoadmapEntity enrollment = enrollmentRepository
                .findByOwnerIdAndActiveSlot(ownerId, CURRENT)
                .orElseThrow(() -> new ResourceNotFoundException("当前学习路线不存在"));
        UserRoadmapNodeEntity state = stateRepository
                .findByUserRoadmapIdAndNodeId(enrollment.getId(), nodeId)
                .orElseThrow(() -> new ResourceNotFoundException("路线节点不存在"));
        RoadmapQuizGenerationJobEntity job = jobRepository
                .findFirstByUserRoadmapNodeIdOrderByCreatedAtDesc(state.getId())
                .orElseThrow(() -> new ResourceNotFoundException("节点测验尚未生成"));
        String latestAttemptId = job.getQuizId() == null ? null : attemptRepository
                .findFirstByOwnerIdAndQuizIdOrderByCreatedAtDesc(ownerId, job.getQuizId())
                .map(com.moxiao.studypilot.assessment.infrastructure.QuizAttemptEntity::getId)
                .orElse(null);
        return new RoadmapNodeQuizResponse(nodeId, state.getQuizStatus().name(),
                job.getQuizId(), latestAttemptId, RoadmapQuizGenerationResponse.from(job));
    }

    @Transactional(readOnly = true)
    public RoadmapQuizContextResponse quizJobContext(
            String jobId, String workerId, String leaseToken
    ) {
        RoadmapQuizGenerationJobEntity job = jobRepository.findById(jobId)
                .orElseThrow(() -> new ResourceNotFoundException("路线测验生成任务不存在"));
        if (!job.hasActiveLease(workerId, leaseToken, Instant.now())) {
            throw new ConflictException("路线测验生成任务租约无效");
        }
        RoadmapNodeEntity node = nodeRepository.findById(job.getNodeId())
                .orElseThrow(() -> new ResourceNotFoundException("路线节点不存在"));
        List<String> prerequisiteIds = prerequisiteRepository
                .findAllByTemplateIdAndNodeId(node.getTemplateId(), node.getId()).stream()
                .map(edge -> edge.getPrerequisiteNodeId()).toList();
        List<RoadmapQuizContextResponse.NodeContext> prerequisites = prerequisiteIds.isEmpty()
                ? List.of()
                : nodeRepository.findAllByTemplateIdAndIdInRoadmapOrder(
                        node.getTemplateId(), prerequisiteIds).stream()
                        .map(this::nodeContext).toList();
        List<String> quizIds = quizRepository
                .findAllByOwnerIdAndRoadmapNodeIdOrderByCreatedAtDesc(
                        job.getOwnerId(), job.getNodeId(), PageRequest.of(0, 5)).stream()
                .map(QuizEntity::getId).toList();
        List<String> recentSignatures = quizIds.isEmpty() ? List.of()
                : questionRepository.findAllByQuizIdIn(quizIds).stream()
                .map(question -> question.getQuestionSignature())
                .filter(signature -> signature != null && !signature.isBlank())
                .distinct().limit(25).toList();
        return new RoadmapQuizContextResponse(
                jobId, job.getOwnerId(), job.getUserRoadmapId(),
                job.getUserRoadmapNodeId(), node.getTemplateId(),
                nodeContext(node), prerequisites,
                recentSignatures, officialDomains(node));
    }

    private RoadmapQuizContextResponse.NodeContext nodeContext(RoadmapNodeEntity node) {
        return new RoadmapQuizContextResponse.NodeContext(
                node.getId(), node.getNodeCode(), node.getTitle(),
                strings(node.getObjectivesJson()), strings(node.getHighFrequencyJson()),
                strings(node.getCommonMistakesJson()), blueprints(node.getQuizBlueprintJson()));
    }

    private List<String> strings(String json) {
        List<String> values = new ArrayList<>();
        for (JsonNode item : objectMapper.readTree(json)) {
            values.add(item.asText());
        }
        return List.copyOf(values);
    }

    private List<RoadmapQuizContextResponse.Blueprint> blueprints(String json) {
        List<RoadmapQuizContextResponse.Blueprint> values = new ArrayList<>();
        for (JsonNode item : objectMapper.readTree(json)) {
            if (item.isObject()) {
                values.add(new RoadmapQuizContextResponse.Blueprint(
                        item.path("prompt").asText(), item.path("timeSensitive").asBoolean(false)));
            } else {
                values.add(new RoadmapQuizContextResponse.Blueprint(item.asText(), false));
            }
        }
        return List.copyOf(values);
    }

    private List<String> officialDomains(RoadmapNodeEntity node) {
        String searchable = (node.getTitle() + " " + node.getSearchKeywordsJson()).toLowerCase();
        if (searchable.contains("spring")) {
            return List.of("docs.spring.io");
        }
        if (searchable.contains("mysql")) {
            return List.of("dev.mysql.com");
        }
        if (searchable.contains("fastapi")) {
            return List.of("fastapi.tiangolo.com");
        }
        return List.of("docs.oracle.com");
    }

    @Transactional
    public RoadmapQuizGenerationResponse retryQuiz(
            String ownerId, String nodeId, RetryRoadmapQuizRequest request
    ) {
        UserRoadmapEntity enrollment = currentEnrollmentForUpdate(ownerId);
        UserRoadmapNodeEntity state = currentNodeForUpdate(enrollment.getId(), nodeId);
        RoadmapQuizGenerationJobEntity replay = jobRepository
                .findByOwnerIdAndUserRoadmapNodeIdAndRetryIdempotencyKey(
                        ownerId, state.getId(), request.idempotencyKey()).orElse(null);
        if (replay != null) {
            return RoadmapQuizGenerationResponse.from(replay);
        }
        RoadmapQuizGenerationJobEntity latest = jobRepository
                .findFirstByUserRoadmapNodeIdOrderByCreatedAtDesc(state.getId())
                .orElseThrow(() -> new ResourceNotFoundException("节点测验生成任务不存在"));
        boolean generationFailed = latest.getStatus() == RoadmapQuizGenerationStatus.FAILED;
        boolean answerFailed = latest.getStatus() == RoadmapQuizGenerationStatus.COMPLETED
                && state.getQuizStatus() == QuizStatus.FAILED;
        if (!generationFailed && !answerFailed) {
            throw new ConflictException("仅生成失败或未通过的节点测验可以重试");
        }
        if (latest.getRetrySequence() >= 3) {
            throw new ConflictException("节点测验重试次数已达上限");
        }
        Instant now = Instant.now();
        RoadmapQuizGenerationJobEntity retry = jobRepository.save(new RoadmapQuizGenerationJobEntity(
                UUID.randomUUID().toString(), ownerId, enrollment.getId(), state.getId(), nodeId,
                latest.getCheckInId(), RoadmapQuizPurpose.NODE, latest.getRetrySequence() + 1,
                request.idempotencyKey(), now));
        state.retryQuizGeneration(now);
        return RoadmapQuizGenerationResponse.from(retry);
    }

    @Transactional
    public RoadmapQuizJobPayload claimQuizJob(String workerId, int leaseSeconds) {
        Instant now = Instant.now();
        leaseReaper.reapExhausted(now);
        RoadmapQuizGenerationJobEntity job = claimMetrics.requireCandidate("quiz",
                jobRepository.findClaimable(now, PageRequest.of(0, 1)), "暂无待生成路线测验");
        job.claim(workerId, leaseSeconds, now);
        claimMetrics.claimed("quiz");
        return payload(job);
    }

    @Transactional
    public RoadmapQuizJobPayload heartbeatQuizJob(
            String jobId, String workerId, String leaseToken, int leaseSeconds
    ) {
        RoadmapQuizGenerationJobEntity job = lockedJob(jobId);
        try {
            job.heartbeat(workerId, leaseToken, leaseSeconds, Instant.now());
        } catch (IllegalArgumentException exception) {
            throw new ConflictException(exception.getMessage());
        }
        return payload(job);
    }

    @Transactional
    public RoadmapQuizJobPayload failQuizJob(
            String jobId, String workerId, String leaseToken, String error
    ) {
        enrollmentRepository.findBoundRoadmapForQuizJobForUpdate(jobId)
                .orElseThrow(() -> new ResourceNotFoundException("路线报名不存在"));
        UserRoadmapNodeEntity state = stateRepository.findBoundStateForQuizJobForUpdate(jobId)
                .orElseThrow(() -> new ResourceNotFoundException("路线节点状态不存在"));
        RoadmapQuizGenerationJobEntity job = lockedJob(jobId);
        Instant now = Instant.now();
        try {
            job.fail(workerId, leaseToken, error, now);
        } catch (IllegalArgumentException exception) {
            throw new ConflictException(exception.getMessage());
        }
        if (job.getStatus() == RoadmapQuizGenerationStatus.FAILED) {
            state.markQuizGenerationFailed(now);
            scheduleRefreshService.request(job.getOwnerId(), now);
        }
        return payload(job);
    }

    @Transactional
    public RoadmapQuizJobPayload createAndCompleteQuizJob(
            String jobId,
            String workerId,
            String leaseToken,
            CompleteRoadmapQuizJobRequest.QuizDraft draft
    ) {
        UserRoadmapEntity enrollment = enrollmentRepository
                .findBoundRoadmapForQuizJobForUpdate(jobId)
                .orElseThrow(() -> new ResourceNotFoundException("路线报名不存在"));
        UserRoadmapNodeEntity state = stateRepository.findBoundStateForQuizJobForUpdate(jobId)
                .orElseThrow(() -> new ResourceNotFoundException("路线节点状态不存在"));
        RoadmapQuizGenerationJobEntity job = lockedJob(jobId);
        Instant now = Instant.now();
        if (job.getStatus() == RoadmapQuizGenerationStatus.COMPLETED) {
            try {
                job.complete(workerId, leaseToken, job.getQuizId(), now);
            } catch (IllegalArgumentException exception) {
                throw new ConflictException(exception.getMessage());
            }
            return payload(job);
        }
        if (!job.hasActiveLease(workerId, leaseToken, now)) {
            throw new ConflictException("路线测验生成任务租约无效");
        }
        CreateQuizRequest request = new CreateQuizRequest(
                job.getOwnerId(), null, null, null, job.getNodeId(),
                job.getUserRoadmapId(), job.getUserRoadmapNodeId(), null,
                enrollment.getTemplateId(), RoadmapQuizPurpose.NODE,
                draft.title(), draft.modelName(), draft.questions());
        QuizService.QuizBundle bundle = quizService.create(request);
        try {
            if (job.complete(workerId, leaseToken, bundle.quiz().getId(), now)) {
                state.markQuizReady(now);
            }
        } catch (IllegalArgumentException exception) {
            throw new ConflictException(exception.getMessage());
        }
        return payload(job);
    }

    @Transactional
    public RoadmapQuizJobPayload completeQuizJob(
            String jobId, String workerId, String leaseToken, String quizId
    ) {
        UserRoadmapEntity enrollment = enrollmentRepository
                .findBoundRoadmapForQuizJobForUpdate(jobId)
                .orElseThrow(() -> new ResourceNotFoundException("路线报名不存在"));
        UserRoadmapNodeEntity state = stateRepository
                .findBoundStateForQuizJobForUpdate(jobId)
                .orElseThrow(() -> new ResourceNotFoundException("路线节点状态不存在"));
        RoadmapQuizGenerationJobEntity job = lockedJob(jobId);
        if (!job.getUserRoadmapId().equals(enrollment.getId())
                || !job.getUserRoadmapNodeId().equals(state.getId())) {
            throw new ConflictException("路线测验生成任务范围已变化");
        }
        QuizEntity quiz = quizRepository.findById(quizId)
                .orElseThrow(() -> new ResourceNotFoundException("节点测验不存在"));
        if (quiz.getUserRoadmapId() == null) {
            quiz.bindLegacyNodeQuiz(enrollment.getId(), state.getId(), enrollment.getTemplateId());
        }
        if (!job.getOwnerId().equals(quiz.getOwnerId())
                || !job.getNodeId().equals(quiz.getRoadmapNodeId())
                || !job.getUserRoadmapId().equals(quiz.getUserRoadmapId())
                || !job.getUserRoadmapNodeId().equals(quiz.getUserRoadmapNodeId())
                || quiz.getPurpose() != RoadmapQuizPurpose.NODE) {
            throw new ConflictException("测验与路线生成任务不匹配");
        }
        Instant now = Instant.now();
        try {
            if (job.complete(workerId, leaseToken, quizId, now)) {
                state.markQuizReady(now);
            }
        } catch (IllegalArgumentException exception) {
            throw new ConflictException(exception.getMessage());
        }
        return payload(job);
    }

    private RoadmapQuizGenerationJobEntity lockedJob(String jobId) {
        return jobRepository.findByIdForUpdate(jobId)
                .orElseThrow(() -> new ResourceNotFoundException("路线测验生成任务不存在"));
    }

    private RoadmapQuizJobPayload payload(RoadmapQuizGenerationJobEntity job) {
        if (job.getCheckInId() == null) {
            return RoadmapQuizJobPayload.quickVerification(job);
        }
        RoadmapNodeCheckInEntity checkIn = checkInRepository.findById(job.getCheckInId())
                .orElseThrow(() -> new ResourceNotFoundException("路线节点打卡不存在"));
        return RoadmapQuizJobPayload.from(job, checkIn);
    }

    private RoadmapNodeCheckInResponse response(RoadmapNodeCheckInEntity checkIn) {
        RoadmapQuizGenerationJobEntity job = jobRepository
                .findAllByCheckInIdOrderByRetrySequenceDesc(checkIn.getId()).stream()
                .findFirst()
                .orElseThrow(() -> new IllegalStateException("路线打卡缺少测验生成任务"));
        return RoadmapNodeCheckInResponse.from(checkIn, job);
    }

    private UserRoadmapEntity currentEnrollmentForUpdate(String ownerId) {
        return enrollmentRepository.findByOwnerIdAndActiveSlotForUpdate(ownerId, CURRENT)
                .orElseThrow(() -> new ResourceNotFoundException("当前学习路线不存在"));
    }

    private UserRoadmapNodeEntity currentNodeForUpdate(String enrollmentId, String nodeId) {
        return stateRepository.findByUserRoadmapIdAndNodeIdForUpdate(enrollmentId, nodeId)
                .orElseThrow(() -> new ResourceNotFoundException("路线节点不存在"));
    }
}
