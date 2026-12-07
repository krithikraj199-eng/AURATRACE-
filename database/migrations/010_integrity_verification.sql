-- Migration 010: Day 17 Blockchain Data Integrity Verification
-- Extends wallet_challenges with full deployment identity columns and adds integrity_verifications.

ALTER TABLE `wallet_challenges`
  ADD COLUMN `deployment_block_hash` CHAR(66) NULL AFTER `contract_address`,
  ADD COLUMN `runtime_bytecode_hash` CHAR(64) NULL AFTER `deployment_block_hash`;

CREATE TABLE IF NOT EXISTS `integrity_verifications` (
  `verification_id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  `verification_uuid` CHAR(36) NOT NULL,
  `scope_type` ENUM('scan', 'event', 'batch', 'product') NOT NULL,
  `target_identifier` VARCHAR(120) NULL,
  `actor_user_id` BIGINT UNSIGNED NULL,
  `chain_id` BIGINT UNSIGNED NULL,
  `contract_address` VARCHAR(42) NULL,
  `deployment_block_hash` CHAR(66) NULL,
  `runtime_bytecode_hash` CHAR(64) NULL,
  `overall_status` VARCHAR(40) NOT NULL,
  `scanned_count` INT UNSIGNED NOT NULL DEFAULT 0,
  `verified_count` INT UNSIGNED NOT NULL DEFAULT 0,
  `mismatch_count` INT UNSIGNED NOT NULL DEFAULT 0,
  `evidence_issue_count` INT UNSIGNED NOT NULL DEFAULT 0,
  `pending_count` INT UNSIGNED NOT NULL DEFAULT 0,
  `unavailable_count` INT UNSIGNED NOT NULL DEFAULT 0,
  `summary_json` JSON NULL,
  `verified_at` DATETIME NOT NULL,
  `created_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`verification_id`),
  UNIQUE KEY `uq_iv_uuid` (`verification_uuid`),
  KEY `idx_iv_scope_time` (`scope_type`, `verified_at`),
  KEY `idx_iv_actor` (`actor_user_id`),
  KEY `idx_iv_target` (`target_identifier`),
  CONSTRAINT `fk_iv_actor_user`
    FOREIGN KEY (`actor_user_id`) REFERENCES `users` (`user_id`)
    ON DELETE SET NULL ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
