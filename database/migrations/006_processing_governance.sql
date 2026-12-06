-- Migration 006: Extend `processing_records` for Day 12 whole-batch botanical processing,
-- yield accounting, moisture tracking, private photo digests, and canonical SHA-256 versioning.
-- Safe & non-destructive: preserves all existing processing records and constraints.

ALTER TABLE `processing_records`
  ADD COLUMN `event_uuid` CHAR(36) NULL AFTER `batch_id`,
  MODIFY COLUMN `process_type` ENUM(
    'cleaning',
    'drying',
    'sorting',
    'grading',
    'cutting',
    'grinding',
    'powdering',
    'extraction',
    'packaging',
    'other'
  ) NOT NULL,
  ADD COLUMN `weight_reduction` DECIMAL(12, 3) NULL AFTER `output_quantity`,
  ADD COLUMN `yield_pct` DECIMAL(6, 2) NULL AFTER `weight_reduction`,
  ADD COLUMN `moisture_before_pct` DECIMAL(5, 2) NULL AFTER `unit`,
  ADD COLUMN `loss_reason` VARCHAR(255) NULL AFTER `facility_location`,
  ADD COLUMN `equipment_notes` VARCHAR(255) NULL AFTER `loss_reason`,
  ADD COLUMN `started_at` DATETIME NULL AFTER `equipment_notes`,
  ADD COLUMN `photo_path` VARCHAR(255) NULL AFTER `notes`,
  ADD COLUMN `photo_sha256` CHAR(64) NULL AFTER `photo_path`,
  ADD COLUMN `hash_schema_version` VARCHAR(16) NOT NULL DEFAULT '1.0' AFTER `record_hash`,
  ADD UNIQUE KEY `uq_processing_event_uuid` (`event_uuid`),
  ADD CONSTRAINT `chk_processing_weight_reduction` CHECK (`weight_reduction` IS NULL OR (`weight_reduction` >= 0 AND `weight_reduction` < `input_quantity`)),
  ADD CONSTRAINT `chk_processing_yield_pct` CHECK (`yield_pct` IS NULL OR (`yield_pct` > 0 AND `yield_pct` <= 100)),
  ADD CONSTRAINT `chk_processing_moisture_before` CHECK (`moisture_before_pct` IS NULL OR (`moisture_before_pct` >= 0 AND `moisture_before_pct` <= 100));
