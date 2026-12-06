package io.capyiot.device.video;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;
import org.springframework.transaction.support.TransactionTemplate;
import org.springframework.transaction.support.TransactionSynchronization;
import org.springframework.transaction.support.TransactionSynchronizationManager;
/** Only the owned primary datasource; Flyway runs once at application startup. */
@Component
final class AssetStore {
    final JdbcTemplate db;final TransactionTemplate tx;
    Runnable outboxWakeup = () -> {};
    AssetStore(JdbcTemplate db,TransactionTemplate tx){this.db=db;this.tx=tx;}
    void outboxWritten() {
        if (!TransactionSynchronizationManager.isActualTransactionActive()
                || !TransactionSynchronizationManager.isSynchronizationActive())
            throw new IllegalStateException("Outbox wakeup requires the owning transaction");
        if (TransactionSynchronizationManager.getSynchronizations().stream()
                .anyMatch(sync -> sync instanceof CommitWakeup wakeup && wakeup.store == this)) return;
        TransactionSynchronizationManager.registerSynchronization(new CommitWakeup(this));
    }
    private static final class CommitWakeup implements TransactionSynchronization {
        private final AssetStore store;
        private CommitWakeup(AssetStore store) { this.store = store; }
        @Override public void afterCommit() { store.outboxWakeup.run(); }
    }
}
