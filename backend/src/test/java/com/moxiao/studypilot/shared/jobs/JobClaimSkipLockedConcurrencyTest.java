package com.moxiao.studypilot.shared.jobs;

import com.moxiao.studypilot.assessment.application.QuizService;
import com.moxiao.studypilot.assessment.infrastructure.CodingEvaluationJobEntity;
import com.moxiao.studypilot.assessment.infrastructure.CodingEvaluationJobJpaRepository;
import com.moxiao.studypilot.assessment.infrastructure.QuizAttemptEntity;
import com.moxiao.studypilot.assessment.infrastructure.QuizAttemptJpaRepository;
import com.moxiao.studypilot.material.application.MaterialJobService;
import com.moxiao.studypilot.material.domain.MaterialCategory;
import com.moxiao.studypilot.material.domain.MaterialType;
import com.moxiao.studypilot.material.infrastructure.MaterialEntity;
import com.moxiao.studypilot.material.infrastructure.MaterialJpaRepository;
import com.moxiao.studypilot.material.infrastructure.MaterialProcessingJobEntity;
import com.moxiao.studypilot.material.infrastructure.MaterialProcessingJobJpaRepository;
import com.moxiao.studypilot.roadmap.application.RoadmapLearningLoopService;
import com.moxiao.studypilot.roadmap.domain.RoadmapQuizPurpose;
import com.moxiao.studypilot.roadmap.infrastructure.RoadmapQuizGenerationJobEntity;
import com.moxiao.studypilot.roadmap.infrastructure.RoadmapQuizGenerationJobJpaRepository;
import com.moxiao.studypilot.shared.error.ResourceNotFoundException;
import com.moxiao.studypilot.user.domain.PrivacyLevel;
import jakarta.persistence.EntityManager;
import jakarta.persistence.LockModeType;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.jdbc.core.ConnectionCallback;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;

import java.time.Instant;
import java.util.ArrayList;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;
import java.util.function.Function;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

@SpringBootTest(properties = "spring.datasource.url=${STUDYPILOT_CLAIM_TEST_DB_URL:jdbc:h2:mem:claim-concurrency;MODE=MySQL;DB_CLOSE_DELAY=-1}")
class JobClaimSkipLockedConcurrencyTest {
    private static final int JOB_COUNT = 8;
    @Autowired MaterialJobService materials;
    @Autowired QuizService quizzes;
    @Autowired RoadmapLearningLoopService roadmap;
    @Autowired MaterialJpaRepository materialRepository;
    @Autowired MaterialProcessingJobJpaRepository materialJobs;
    @Autowired QuizAttemptJpaRepository attempts;
    @Autowired CodingEvaluationJobJpaRepository codingJobs;
    @Autowired RoadmapQuizGenerationJobJpaRepository roadmapJobs;
    @Autowired PlatformTransactionManager transactionManager;
    @Autowired EntityManager entityManager;
    @Autowired JdbcTemplate jdbc;

    @Test
    void materialClaimsSkipLockedRowsAndNeverDuplicate() throws Exception {
        var jobs = new ArrayList<String>();
        for (int i = 0; i < JOB_COUNT; i++) {
            Instant created = createdAt(i);
            String materialId = id();
            materialRepository.saveAndFlush(new MaterialEntity(materialId, id(), "Text", MaterialType.WEB_PAGE,
                    MaterialCategory.LEARNING_MATERIAL, PrivacyLevel.NORMAL, "https://example.org", created));
            String jobId = id();
            materialJobs.saveAndFlush(new MaterialProcessingJobEntity(jobId, materialId, created));
            jobs.add(jobId);
        }
        verifyClaims(jobs, MaterialProcessingJobEntity.class, worker -> materials.claim(worker, 120).jobId());
    }

    @Test
    void codingClaimsSkipLockedRowsAndNeverDuplicate() throws Exception {
        var jobs = new ArrayList<String>();
        for (int i = 0; i < JOB_COUNT; i++) {
            Instant created = createdAt(i);
            String attemptId = id();
            attempts.saveAndFlush(new QuizAttemptEntity(attemptId, id(), id(), 0, "{\"answers\":[]}", created));
            String jobId = id();
            codingJobs.saveAndFlush(new CodingEvaluationJobEntity(jobId, attemptId, created));
            jobs.add(jobId);
        }
        verifyClaims(jobs, CodingEvaluationJobEntity.class, worker -> quizzes.claimCodingJob(worker, 120).jobId());
    }

    @Test
    void roadmapClaimsSkipLockedRowsAndNeverDuplicate() throws Exception {
        var jobs = new ArrayList<String>();
        for (int i = 0; i < JOB_COUNT; i++) {
            String jobId = id();
            roadmapJobs.saveAndFlush(new RoadmapQuizGenerationJobEntity(jobId, id(), id(), id(), id(), null,
                    RoadmapQuizPurpose.NODE, 0, createdAt(i)));
            jobs.add(jobId);
        }
        verifyClaims(jobs, RoadmapQuizGenerationJobEntity.class, worker -> roadmap.claimQuizJob(worker, 120).id());
    }

    private void verifyClaims(List<String> expected, Class<?> entityType, Function<String, String> claim)
            throws Exception {
        boolean mysql = jdbc.execute((ConnectionCallback<Boolean>) connection ->
                connection.getMetaData().getDatabaseProductName().equals("MySQL"));
        var pool = Executors.newFixedThreadPool(JOB_COUNT);
        var firstLocked = new CountDownLatch(1);
        var releaseFirst = new CountDownLatch(1);
        try {
            var first = pool.submit(() -> new TransactionTemplate(transactionManager).execute(status -> {
                // H2 may lock the candidate set before sorting. Lock a single row by its key on H2.
                String id = null;
                if (mysql) {
                    id = claim.apply("first-worker");
                } else {
                    assertThat(entityManager.find(entityType, expected.get(0), LockModeType.PESSIMISTIC_WRITE))
                            .isNotNull();
                }
                firstLocked.countDown();
                await(releaseFirst);
                return id;
            }));
            assertThat(firstLocked.await(5, TimeUnit.SECONDS)).isTrue();
            var second = pool.submit(() -> claim.apply("second-worker"));
            var claimed = new ArrayList<String>();
            claimed.add(second.get(2, TimeUnit.SECONDS));
            assertThat(claimed.get(0)).isEqualTo(expected.get(1));
            releaseFirst.countDown();
            if (mysql) {
                claimed.add(first.get(5, TimeUnit.SECONDS));
            } else {
                first.get(5, TimeUnit.SECONDS);
            }

            var start = new CountDownLatch(1);
            var rest = new ArrayList<Future<String>>();
            for (int i = claimed.size(); i < JOB_COUNT; i++) {
                String worker = "worker-" + i;
                rest.add(pool.submit(() -> {
                    await(start);
                    return claimWithRetry(claim, worker);
                }));
            }
            start.countDown();
            for (var future : rest) {
                claimed.add(future.get(5, TimeUnit.SECONDS));
            }
            assertThat(claimed).containsExactlyInAnyOrderElementsOf(expected);
            assertThatThrownBy(() -> claim.apply("empty-worker")).isInstanceOf(ResourceNotFoundException.class);
        } finally {
            releaseFirst.countDown();
            pool.shutdownNow();
        }
    }

    private static String claimWithRetry(Function<String, String> claim, String worker) throws InterruptedException {
        for (int attempt = 0; attempt < 100; attempt++) {
            try {
                return claim.apply(worker);
            } catch (ResourceNotFoundException emptyWhileOtherTransactionsHoldLocks) {
                Thread.sleep(10);
            }
        }
        throw new AssertionError("A pending job was lost");
    }

    private static void await(CountDownLatch latch) {
        try {
            if (!latch.await(10, TimeUnit.SECONDS)) {
                throw new IllegalStateException("Concurrent test did not reach its synchronization point");
            }
        } catch (InterruptedException exception) {
            Thread.currentThread().interrupt();
            throw new IllegalStateException(exception);
        }
    }

    private static Instant createdAt(int index) {
        return Instant.parse("2026-12-03T00:00:00Z").plusSeconds(index);
    }

    private static String id() {
        return UUID.randomUUID().toString();
    }
}
