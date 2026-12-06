-- Migration 007: Extend `quality_reports` for Day 13 laboratory QA governance,
-- event_uuid deduplication, foreign matter screening, visual adulteration screening,
-- private certificate digest verification, and canonical hash schema versioning.
-- Safe & non-destructive: preserves all existing quality report rows and constraints.

ALTER TABLE `quality_reports`
  ADD COLUMN `event_uuid` CHAR(36) NULL AFTER `batch_id`,
  ADD COLUMN `laboratory_name` VARCHAR(160) NULL AFTER `report_code`,
  ADD COLUMN `foreign_matter_pct` DECIMAL(5, 2) NULL AFTER `heavy_metals_ppm`,
  ADD COLUMN `visual_adulteration_pass` TINYINT(1) NOT NULL DEFAULT 1 AFTER `microbial_pass`,
  ADD COLUMN `certificate_sha256` CHAR(64) NULL AFTER `certificate_path`,
  ADD COLUMN `hash_schema_version` VARCHAR(16) NOT NULL DEFAULT '1.0' AFTER `record_hash`,
  ADD UNIQUE KEY `uq_quality_event_uuid` (`event_uuid`),
  ADD CONSTRAINT `chk_quality_foreign_matter` CHECK (`foreign_matter_pct` IS NULL OR (`foreign_matter_pct` >= 0 AND `foreign_matter_pct` <= 100));
