package com.moxiao.studypilot.agent.usage;

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.ArrayList;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;
import java.util.function.IntFunction;

import static org.assertj.core.api.Assertions.assertThat;

@SpringBootTest
class AssistantUsageConcurrencyTest {
    private static final int THREADS = 32;
    private static final String MODEL = "deepseek-flash";
    private final String owner = UUID.randomUUID().toString();
    private final Instant at = Instant.now();

    @Autowired AssistantUsageService service;
    @Autowired AssistantUsageBudgetJpaRepository budgets;
    @Autowired AssistantUsageReservationJpaRepository reservations;
    @Autowired AssistantModelUsageJpaRepository usage;
    @Autowired ModelPricingCatalog pricing;

    @Test
    void concurrentReservationsCannotOversellCallCount() throws Exception {
        budget(5, null);
        var permits = race(i -> service.reserve(reserve(UUID.randomUUID().toString()), at));
        assertThat(permits).filteredOn(BudgetPermit::allowed).hasSize(5);
        assertThat(permits).filteredOn(permit -> !permit.allowed()).hasSize(27)
                .allMatch(permit -> permit.reason().equals("DAILY_MODEL_CALLS_EXHAUSTED"));
        assertThat(activeHolds()).hasSize(5);
    }

    @Test
    void concurrentReservationsCannotOversellExactCost() throws Exception {
        var unitCost = pricing.holdCost(MODEL, 1000, 512, at).orElseThrow();
        var ceiling = unitCost.multiply(BigDecimal.valueOf(5));
        budget(null, ceiling);
        var permits = race(i -> service.reserve(reserve(UUID.randomUUID().toString()), at));
        assertThat(permits).filteredOn(BudgetPermit::allowed).hasSize(5);
        var held = activeHolds();
        assertThat(held).hasSize(5);
        assertThat(held.stream().map(AssistantUsageReservationEntity::getReservedCost)
                .reduce(BigDecimal.ZERO, BigDecimal::add)).isEqualByComparingTo(ceiling);
    }

    @Test
    void retriesAtTheBudgetLimitShareOnePermitAndOneCharge() throws Exception {
        budget(1, null);
        String id = UUID.randomUUID().toString();
        var permits = race(i -> service.reserve(reserve(id), at));
        assertThat(permits).allMatch(BudgetPermit::allowed).containsOnly(permits.get(0));
        assertThat(activeHolds()).hasSize(1);
        var records = race(i -> service.record(record(id)));
        assertThat(records).filteredOn(record -> !record.duplicate()).hasSize(1);
        assertThat(records).allSatisfy(result -> {
            assertThat(result.id()).isEqualTo(id);
            assertThat(result.estimatedCost()).isEqualByComparingTo(records.get(0).estimatedCost());
        });
        assertOneCharge();
        assertThat(reservations.findById(id).orElseThrow().getState()).isEqualTo("FINALIZED");
    }

    @Test
    void reserveRecordAndReleaseCanRaceWithoutLeavingAnActiveHold() throws Exception {
        budget(1, null);
        String id = UUID.randomUUID().toString();
        race(i -> switch (i % 3) {
            case 0 -> service.reserve(reserve(id), at);
            case 1 -> service.record(record(id));
            default -> service.release(id, owner, at);
        });
        assertOneCharge();
        assertThat(service.reserve(reserve(id), at).allowed()).isFalse();
        assertThat(service.reserve(reserve(UUID.randomUUID().toString()), at).reason())
                .isEqualTo("DAILY_MODEL_CALLS_EXHAUSTED");
    }

    @Test
    void aUsageRecordedBeforeReserveCannotCreateAHold() {
        budget(5, null);
        String id = UUID.randomUUID().toString();
        service.record(record(id));
        assertThat(service.reserve(reserve(id), at).allowed()).isFalse();
        assertOneCharge();
    }

    private List<AssistantUsageReservationEntity> activeHolds() {
        return reservations.findAllByOwnerIdAndStateAndExpiresAtAfter(owner, "RESERVED", at);
    }

    private void assertOneCharge() {
        assertThat(activeHolds()).isEmpty();
        assertThat(usage.findAllByOwnerIdAndOccurredAtGreaterThanEqualAndOccurredAtLessThan(
                owner, at.minusSeconds(1), at.plusSeconds(1))).hasSize(1);
    }

    private void budget(Integer calls, BigDecimal cost) {
        budgets.saveAndFlush(new AssistantUsageBudgetEntity(owner, calls, cost, 512, "USD", at));
    }

    private ReserveUsageCommand reserve(String id) {
        return new ReserveUsageCommand(id, owner, "conversation", "turn", "KNOWLEDGE_QA", "deepseek", MODEL, 1000);
    }

    private RecordUsageCommand record(String id) {
        return new RecordUsageCommand(id, owner, "conversation", "turn", null, "deepseek", "KNOWLEDGE_QA",
                "SUCCEEDED", new ModelUsage(MODEL, 1000, 0, 200, 0, 20L), at);
    }

    private static <T> List<T> race(IntFunction<T> action) throws Exception {
        var ready = new CountDownLatch(THREADS);
        var start = new CountDownLatch(1);
        var pool = Executors.newFixedThreadPool(THREADS);
        try {
            var futures = new ArrayList<Future<T>>();
            for (int i = 0; i < THREADS; i++) {
                int index = i;
                futures.add(pool.submit(() -> {
                    ready.countDown();
                    if (!start.await(10, TimeUnit.SECONDS)) {
                        throw new IllegalStateException("Concurrent test did not start");
                    }
                    return action.apply(index);
                }));
            }
            assertThat(ready.await(10, TimeUnit.SECONDS)).isTrue();
            start.countDown();
            var results = new ArrayList<T>();
            for (var future : futures) {
                results.add(future.get(20, TimeUnit.SECONDS));
            }
            return results;
        } finally {
            pool.shutdownNow();
        }
    }
}
