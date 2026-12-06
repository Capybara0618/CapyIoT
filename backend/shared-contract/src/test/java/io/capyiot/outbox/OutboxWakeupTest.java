package io.capyiot.outbox;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.*;

import com.fasterxml.jackson.databind.ObjectMapper;
import java.time.Duration;
import java.util.List;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;
import org.junit.jupiter.api.Test;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.core.RowMapper;
import org.springframework.kafka.core.KafkaTemplate;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.SimpleTransactionStatus;

class OutboxWakeupTest {
    @SuppressWarnings("unchecked")
    private OutboxRelay relay(JdbcTemplate jdbc, boolean scheduled) {
        var manager = mock(PlatformTransactionManager.class);
        when(manager.getTransaction(any())).thenAnswer(ignored -> new SimpleTransactionStatus());
        return new OutboxRelay(jdbc, mock(KafkaTemplate.class), new ObjectMapper(), manager, scheduled, 8);
    }

    @Test void wakeupsAreAsyncCoalescedAndIncludeCommitDuringDispatch() throws Exception {
        var entered = new CountDownLatch(1);
        var release = new CountDownLatch(1);
        var secondScan = new CountDownLatch(1);
        var scans = new AtomicInteger();
        var jdbc = new JdbcTemplate() {
            @Override public <T> List<T> query(String sql, RowMapper<T> mapper) {
                assertEquals("outbox-commit-wakeup", Thread.currentThread().getName());
                if (scans.incrementAndGet() == 1) {
                    entered.countDown();
                    try { assertTrue(release.await(5, TimeUnit.SECONDS)); }
                    catch (InterruptedException interrupted) { throw new AssertionError(interrupted); }
                } else secondScan.countDown();
                return List.of();
            }
        };
        try (var relay = relay(jdbc, true)) {
            relay.requestDispatch();
            assertTrue(entered.await(5, TimeUnit.SECONDS));
            assertTimeoutPreemptively(Duration.ofSeconds(2), () -> {
                for (int i = 0; i < 1000; i++) relay.requestDispatch();
            });
            release.countDown();
            assertTrue(secondScan.await(5, TimeUnit.SECONDS));
        } finally { release.countDown(); }
        assertEquals(2, scans.get());
    }

    @Test void scheduledScanStillWorksWithoutAnyWakeupAndClosedRelayIgnoresHints() {
        var scans = new AtomicInteger();
        var jdbc = new JdbcTemplate() {
            @Override public <T> List<T> query(String sql, RowMapper<T> mapper) {
                scans.incrementAndGet(); return List.of();
            }
        };
        var relay = relay(jdbc, true);
        try { relay.tick(); assertEquals(1, scans.get()); }
        finally { relay.close(); }
        relay.requestDispatch();
        assertEquals(1, scans.get());
    }

    @Test void disabledRuntimeDoesNotStartAnAsyncSender() {
        var jdbc = mock(JdbcTemplate.class);
        try (var relay = relay(jdbc, false)) {
            relay.requestDispatch(); relay.tick();
        }
        verifyNoInteractions(jdbc);
    }
}
