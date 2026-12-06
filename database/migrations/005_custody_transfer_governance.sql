-- Migration 005: Extend `custody_transfers` for Day 11 two-party handover governance
-- Safe & non-destructive: preserves existing transfer records, supports cancelled closures,
-- event_uuid deduplication, handover region/accuracy metadata, dispute/cancel attribution,
-- and hash schema versioning.

ALTER TABLE `custody_transfers`
  ADD COLUMN `event_uuid` CHAR(36) NULL AFTER `batch_id`,
  ADD COLUMN `handover_region` VARCHAR(160) NULL AFTER `unit`,
  ADD COLUMN `location_accuracy_m` DECIMAL(10, 2) NULL AFTER `transfer_longitude`,
  ADD COLUMN `location_captured_at` DATETIME NULL AFTER `location_capture_method`,
  MODIFY COLUMN `transfer_status` ENUM('initiated', 'in_transit', 'received', 'disputed', 'cancelled') NOT NULL DEFAULT 'initiated',
  ADD COLUMN `decision_reason` TEXT NULL AFTER `remarks`,
  ADD COLUMN `decided_by` BIGINT UNSIGNED NULL AFTER `decision_reason`,
  ADD COLUMN `decided_at` DATETIME NULL AFTER `decided_by`,
  ADD COLUMN `hash_schema_version` VARCHAR(16) NOT NULL DEFAULT '1.0' AFTER `record_hash`,
  ADD UNIQUE KEY `uq_transfer_event_uuid` (`event_uuid`),
  ADD KEY `idx_transfer_decided_by` (`decided_by`),
  ADD CONSTRAINT `fk_transfer_decided_by`
    FOREIGN KEY (`decided_by`) REFERENCES `users` (`user_id`)
    ON DELETE SET NULL ON UPDATE CASCADE,
  ADD CONSTRAINT `chk_transfer_accuracy` CHECK (`location_accuracy_m` IS NULL OR `location_accuracy_m` >= 0);
