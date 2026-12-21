-- Migration 012: Day 23 Composite Performance Indexes (Non-Destructive)
-- Eliminates full-index scans and filesorts on integrity filtering, audit logs,
-- custody dispatch queues, batch dashboards, and active QR lookups.
-- Executed idempotently by app/db.py via information_schema.STATISTICS checks.

CREATE INDEX idx_btx_status_type_id ON blockchain_transactions (tx_status, event_type, tx_record_id);
CREATE INDEX idx_btx_type_status_id ON blockchain_transactions (event_type, tx_status, tx_record_id);
CREATE INDEX idx_btx_batch_id ON blockchain_transactions (batch_code, tx_record_id);
CREATE INDEX idx_btx_entity_id ON blockchain_transactions (entity_type, entity_id, tx_record_id);

CREATE INDEX idx_audit_entity_id ON audit_logs (entity_type, audit_id);
CREATE INDEX idx_audit_created_id ON audit_logs (created_at, audit_id);
CREATE INDEX idx_audit_actor_id ON audit_logs (actor_user_id, audit_id);

CREATE INDEX idx_hb_collector_created_id ON herb_batches (collector_id, created_at, batch_id);
CREATE INDEX idx_hb_custodian_status_upd ON herb_batches (current_custodian_id, batch_status, updated_at);
CREATE INDEX idx_hb_status_rem ON herb_batches (batch_status, remaining_quantity);

CREATE INDEX idx_transfer_to_status_disp ON custody_transfers (to_user_id, transfer_status, dispatch_time, transfer_id);
CREATE INDEX idx_transfer_batch_status_id ON custody_transfers (batch_id, transfer_status, transfer_id);

CREATE INDEX idx_proc_proc_date_id ON processing_records (processor_id, processed_at, processing_id);
CREATE INDEX idx_qa_insp_tested_id ON quality_reports (inspector_id, tested_at, report_id);
CREATE INDEX idx_qr_prod_active_id ON qr_codes (product_id, is_active, qr_id);
CREATE INDEX idx_users_approval_created ON users (approval_status, created_at);
