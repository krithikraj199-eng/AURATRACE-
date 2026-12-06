-- Migration 004: Add separate `location_captured_at` and `hash_schema_version` to `collection_records`
-- Safe & non-destructive: preserves all existing collection records (defaulting hash_schema_version to '1.0').

ALTER TABLE `collection_records`
  ADD COLUMN `location_captured_at` DATETIME NULL AFTER `location_capture_method`,
  ADD COLUMN `hash_schema_version` VARCHAR(16) NOT NULL DEFAULT '1.0' AFTER `record_hash`;
