package com.moxiao.studypilot.assessment.infrastructure;

import jakarta.persistence.LockModeType;
import jakarta.persistence.QueryHint;
import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Lock;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.jpa.repository.QueryHints;

import java.time.Instant;
import java.util.List;

public interface CodingEvaluationJobJpaRepository
        extends JpaRepository<CodingEvaluationJobEntity, String> {

    @Lock(LockModeType.PESSIMISTIC_WRITE)
    @QueryHints(@QueryHint(name = "jakarta.persistence.lock.timeout", value = "-2"))
    @Query("""
            select job from CodingEvaluationJobEntity job
            where job.attemptCount < 3
              and (job.status = 'PENDING'
                   or (job.status in ('PROCESSING', 'LEASED') and job.leaseUntil < :now))
            order by job.createdAt
            """)
    List<CodingEvaluationJobEntity> findClaimable(Instant now, Pageable pageable);
}
