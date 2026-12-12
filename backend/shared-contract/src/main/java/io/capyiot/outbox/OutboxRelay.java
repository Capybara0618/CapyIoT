package io.capyiot.outbox;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.ObjectMapper;
import io.capyiot.contract.Telemetry;
import java.time.Instant;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.concurrent.CompletableFuture;
import java.util.UUID;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.ArrayBlockingQueue;
import java.util.concurrent.ThreadPoolExecutor;
import java.util.concurrent.RejectedExecutionException;
import java.util.concurrent.atomic.AtomicBoolean;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.kafka.core.KafkaTemplate;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.TransactionDefinition;
import org.springframework.transaction.support.TransactionSynchronizationManager;
import org.springframework.transaction.support.TransactionTemplate;

/** MySQL-backed relay for services that own an outbox. Each instance uses only its service database. */
public final class OutboxRelay implements AutoCloseable {
    public record Dead(long id, String eventId, String eventType, String topic, int attempts,
            String error, Instant createdAt) {}
    private record Delivery(long id, String eventId, String topic, String key, String json, int attempts, String traceParent) {}

    private static final System.Logger LOG = System.getLogger(OutboxRelay.class.getName());
    private final JdbcTemplate jdbc;
    private final KafkaTemplate<String, String> kafka;
    private final ObjectMapper json;
    private final TransactionTemplate claim;
    private final boolean scheduled;
    private final int maxAttempts, batchSize;
    private final AtomicBoolean requested = new AtomicBoolean(), workerScheduled = new AtomicBoolean();
    private volatile boolean closed;
    // One coalesced wakeup, never one queued task per event.
    private final ThreadPoolExecutor wakeups = new ThreadPoolExecutor(1, 1, 0, TimeUnit.SECONDS,
            new ArrayBlockingQueue<>(1), task -> {
                var thread = new Thread(task, "outbox-commit-wakeup");
                thread.setDaemon(true); return thread;
            }, new ThreadPoolExecutor.AbortPolicy());

    public OutboxRelay(JdbcTemplate jdbc, KafkaTemplate<String, String> kafka, ObjectMapper json,
            PlatformTransactionManager manager, boolean scheduled, int maxAttempts) {
        this(jdbc, kafka, json, manager, scheduled, maxAttempts, 1);
    }

    public OutboxRelay(JdbcTemplate jdbc, KafkaTemplate<String, String> kafka, ObjectMapper json,
            PlatformTransactionManager manager, boolean scheduled, int maxAttempts, int batchSize) {
        if (batchSize < 1 || batchSize > 64) throw new IllegalArgumentException("Invalid outbox batch size");
        this.batchSize = batchSize;
        this.jdbc = jdbc;
        this.kafka = kafka;
        this.json = json;
        this.scheduled = scheduled;
        this.maxAttempts = maxAttempts;
        if (maxAttempts < 1) throw new IllegalArgumentException("Outbox max attempts must be positive");
        this.claim = new TransactionTemplate(manager);
        this.claim.setIsolationLevel(TransactionDefinition.ISOLATION_READ_COMMITTED);
    }

    public void enqueue(String campus, String aggregate, String id, String type, String eventId,
            String topic, Object event) {
        if (!TransactionSynchronizationManager.isActualTransactionActive()) {
            throw new IllegalStateException("Outbox must be written in the business transaction");
        }
        String jsonBody;
        try {
            jsonBody = json.writeValueAsString(event);
        } catch (JsonProcessingException failure) {
            throw new IllegalStateException("Cannot serialize outbox event", failure);
        }
        jdbc.update("""
                INSERT INTO outbox_event(campus_id,aggregate_type,aggregate_id,event_type,event_id,topic,message_key,payload_json,trace_parent)
                VALUES (?,?,?,?,?,?,?,?,?)
                """, campus, aggregate, id, type, eventId, topic, id, jsonBody, Telemetry.traceParent());
    }

    @Scheduled(fixedDelayString = "${capyiot.outbox-delay-ms:500}")
    public void tick() {
        if (scheduled) dispatch();
    }

    public void dispatch() {
        dispatchBatch();
    }

    // Never claim two records of the same topic/key, even if the first is leased
    // or in backoff. Different keys can be in flight at the same time.
    private List<Delivery> reserve(String lease, int limit) {
        return claim.execute(status -> {
            var ready = jdbc.query("""
                SELECT candidate.id,candidate.event_id,candidate.topic,candidate.message_key,
                    candidate.payload_json,candidate.retry_count,candidate.trace_parent
                FROM outbox_event candidate
                WHERE candidate.id >= (
                    SELECT MIN(due.id) FROM outbox_event due FORCE INDEX (ix_outbox_delivery)
                    WHERE due.status IN ('PENDING','RETRY') AND due.next_retry_at<=CURRENT_TIMESTAMP(3))
                  AND candidate.status IN ('PENDING','RETRY') AND candidate.next_retry_at<=CURRENT_TIMESTAMP(3)
                  AND NOT EXISTS (
                    SELECT 1 FROM outbox_event predecessor
                    WHERE predecessor.topic=candidate.topic AND predecessor.message_key=candidate.message_key
                      AND predecessor.status IN ('PENDING','RETRY') AND predecessor.id<candidate.id)
                ORDER BY candidate.id LIMIT %d FOR UPDATE SKIP LOCKED
                """.formatted(limit), (rs, row) -> new Delivery(rs.getLong(1), rs.getString(2),
                    rs.getString(3), rs.getString(4), rs.getString(5), rs.getInt(6), rs.getString(7)));
            if (!ready.isEmpty()) {
                var args = new ArrayList<Object>();
                args.add(lease);
                ready.forEach(item -> args.add(item.id()));
                int updated = jdbc.update("""
                        UPDATE outbox_event SET delivery_token=?,next_retry_at=TIMESTAMPADD(SECOND,60,CURRENT_TIMESTAMP(3))
                        WHERE id IN (%s)
                        """.formatted(parameters(ready.size())), args.toArray());
                if (updated != ready.size()) throw new IllegalStateException("Incomplete outbox lease");
            }
            return ready;
        });
    }

    private static String parameters(int size) {
        return String.join(",", Collections.nCopies(size, "?"));
    }

    private record Pending(Delivery item, CompletableFuture<?> ack) {}

    // Kafka calls and acknowledgement waits must not hold the SQL locks. Keep
    // the sequential mode for other service domains unless explicitly opted in.
    private synchronized boolean dispatchBatch() {
        int budget = Math.max(20, batchSize);
        while (budget > 0 && !closed && !io.capyiot.contract.RuntimeGate.draining()) {
            String lease = UUID.randomUUID().toString();
            var ready = reserve(lease, Math.min(batchSize, budget));
            if (ready.isEmpty()) return false;
            if (!deliver(ready, lease)) return false;
            budget -= ready.size();
        }
        return budget == 0;
    }

    private boolean deliver(List<Delivery> ready, String lease) {
        var pending = new ArrayList<Pending>(ready.size());
        long submitUntil = System.nanoTime() + TimeUnit.SECONDS.toNanos(15);
        for (var item : ready) {
            if (closed || Thread.currentThread().isInterrupted()
                    || io.capyiot.contract.RuntimeGate.draining() || System.nanoTime() >= submitUntil) {
                break;
            }
            try (var scope = Telemetry.parent(item.traceParent())) {
                pending.add(new Pending(item, kafka.send(item.topic(), item.key(), item.json())));
            } catch (RuntimeException failedSend) {
                pending.add(new Pending(item, CompletableFuture.failedFuture(failedSend)));
            }
        }
        if (pending.size() < ready.size()) {
            // These rows never reached the producer. Do not charge them an attempt
            // or park unrelated devices until the 60-second lease expires.
            var args = new ArrayList<Object>();
            args.add(lease);
            for (int i = pending.size(); i < ready.size(); i++) args.add(ready.get(i).id());
            jdbc.update("""
                    UPDATE outbox_event SET delivery_token=NULL,next_retry_at=CURRENT_TIMESTAMP(3)
                    WHERE delivery_token=? AND id IN (%s)
                    """.formatted(parameters(ready.size() - pending.size())), args.toArray());
        }
        // Start the shared ACK budget after the last possibly blocking send.
        // Device producer limits: 15s to submit + 5s max block + 15s for ACKs < 60s lease.
        long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(15);
        var sent = new ArrayList<Long>();
        for (var result : pending) {
            try {
                result.ack().get(Math.max(0, deadline - System.nanoTime()), TimeUnit.NANOSECONDS);
                sent.add(result.item().id());
            } catch (InterruptedException stopping) {
                Thread.currentThread().interrupt();
                return false;
            } catch (java.util.concurrent.TimeoutException unknown) {
                // A local wait timeout does not cancel an in-flight Kafka send.
                // Only a terminal producer failure can be retried immediately.
                LOG.log(System.Logger.Level.WARNING, "Unconfirmed outbox delivery {0}; retaining lease",
                        result.item().eventId());
            } catch (Exception failure) {
                retryLater(result.item(), lease, failure);
            }
        }
        if (!sent.isEmpty()) {
            var args = new ArrayList<Object>();
            args.add(lease);
            args.addAll(sent);
            // Fence by both row and lease: a late ack cannot finish another owner's claim.
            jdbc.update("""
                    UPDATE outbox_event SET status='SENT',sent_at=CURRENT_TIMESTAMP(3),delivery_token=NULL,last_error=NULL
                    WHERE delivery_token=? AND id IN (%s)
                    """.formatted(parameters(sent.size())), args.toArray());
        }
        return sent.size() == ready.size();
    }

    private void retryLater(Delivery delivery, String lease, Exception failure) {
        int attempts = delivery.attempts() + 1;
        String error = failure.getCause() == null ? failure.getClass().getSimpleName()
                : failure.getCause().getClass().getSimpleName();
        jdbc.update("""
                UPDATE outbox_event SET status=?,retry_count=?,last_error=?,delivery_token=NULL,
                    next_retry_at=TIMESTAMPADD(SECOND,?,CURRENT_TIMESTAMP(3))
                WHERE id=? AND delivery_token=?
                """, attempts >= maxAttempts ? "DEAD" : "RETRY", attempts, error,
                Math.min(60, 1 << Math.min(attempts, 6)), delivery.id(), lease);
        LOG.log(System.Logger.Level.WARNING, "Outbox delivery failed for event {0} (attempt {1}, {2})",
                delivery.eventId(), attempts, error);
    }

    /** Best-effort latency hint; durable rows and scheduled retry remain authoritative. */
    public void requestDispatch() {
        if (!scheduled || closed) return;
        requested.set(true);
        if (!workerScheduled.compareAndSet(false, true)) return;
        try { wakeups.execute(this::flushRequested); }
        catch (RejectedExecutionException stopping) { workerScheduled.set(false); }
    }

    private void flushRequested() {
        try {
            do {
                requested.set(false);
                if (closed || io.capyiot.contract.RuntimeGate.draining()) return;
                if (dispatchBatch()) requested.set(true);
            } while (requested.get() && !closed);
        } catch (RuntimeException unavailable) {
            LOG.log(System.Logger.Level.WARNING, "Outbox commit wakeup failed; scheduled delivery will retry");
        } finally {
            workerScheduled.set(false);
            // Include commits racing with the final empty query.
            if (requested.get() && !closed) requestDispatch();
        }
    }

    @Override public void close() {
        closed = true;
        wakeups.shutdown();
        try { if (!wakeups.awaitTermination(30, TimeUnit.SECONDS)) wakeups.shutdownNow(); }
        catch (InterruptedException interrupted) { wakeups.shutdownNow(); Thread.currentThread().interrupt(); }
    }

    public List<Dead> dead(String campus, long after, int size) {
        return jdbc.query("""
                SELECT id,event_id,event_type,topic,retry_count,last_error,created_at FROM outbox_event
                WHERE campus_id=? AND status='DEAD' AND id>? ORDER BY id LIMIT ?
                """, (rs, row) -> new Dead(rs.getLong(1), rs.getString(2), rs.getString(3), rs.getString(4),
                rs.getInt(5), rs.getString(6), rs.getTimestamp(7).toInstant()), campus, after, size);
    }

    public boolean retry(String campus, long id, String actor) {
        return jdbc.update("""
                UPDATE outbox_event SET status='RETRY',retry_count=0,next_retry_at=CURRENT_TIMESTAMP(3),
                    retried_by=?,retried_at=CURRENT_TIMESTAMP(3)
                WHERE campus_id=? AND status='DEAD' AND id=?
                """, actor, campus, id) == 1;
    }
}
