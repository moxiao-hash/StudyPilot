package com.moxiao.studypilot.shared.jobs;

import com.moxiao.studypilot.shared.error.ResourceNotFoundException;
import io.micrometer.core.instrument.MeterRegistry;
import org.springframework.stereotype.Component;

import java.util.List;

@Component
public class JobClaimMetrics {
    private final MeterRegistry registry;

    public JobClaimMetrics(MeterRegistry registry) {
        this.registry = registry;
    }

    public <T> T requireCandidate(String queue, List<T> candidates, String emptyMessage) {
        if (candidates.isEmpty()) {
            empty(queue);
            throw new ResourceNotFoundException(emptyMessage);
        }
        return candidates.get(0);
    }

    public void claimed(String queue) {
        registry.counter("studypilot_job_claim_total", "queue", queue, "result", "claimed").increment();
    }

    public void empty(String queue) {
        registry.counter("studypilot_job_claim_total", "queue", queue, "result", "empty").increment();
    }
}
