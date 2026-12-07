-- Migration 009: Day 15 Flask-to-Blockchain Integration & Stakeholder Wallet Governance
-- Safe & idempotent schema upgrades without destructive operations.

ALTER TABLE `users`
  ADD COLUMN `wallet_ownership_verified` TINYINT(1) NOT NULL DEFAULT 0 AFTER `wallet_address`,
  ADD COLUMN `wallet_verified_at` DATETIME NULL AFTER `wallet_ownership_verified`,
  ADD COLUMN `wallet_governance_state` ENUM(
    'unlinked',
    'linked_unverified',
    'ownership_verified',
    'role_pending',
    'role_authorized',
    'revocation_pending',
    'revoked_or_mismatched'
  ) NOT NULL DEFAULT 'unlinked' AFTER `wallet_verified_at`,
  ADD COLUMN `onchain_role_name` VARCHAR(40) NULL AFTER `wallet_governance_state`,
  ADD COLUMN `onchain_role_authorized` TINYINT(1) NOT NULL DEFAULT 0 AFTER `onchain_role_name`,
  ADD COLUMN `onchain_role_tx_hash` CHAR(66) NULL AFTER `onchain_role_authorized`,
  ADD COLUMN `onchain_role_block_number` BIGINT UNSIGNED NULL AFTER `onchain_role_tx_hash`,
  ADD COLUMN `onchain_role_synced_at` DATETIME NULL AFTER `onchain_role_block_number`,
  ADD COLUMN `wallet_notes` VARCHAR(255) NULL AFTER `onchain_role_synced_at`,
  ADD UNIQUE KEY `uq_users_wallet_address` (`wallet_address`),
  ADD KEY `idx_users_wallet_state` (`wallet_governance_state`);

CREATE TABLE IF NOT EXISTS `wallet_challenges` (
  `challenge_id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  `challenge_uuid` CHAR(36) NOT NULL,
  `user_id` BIGINT UNSIGNED NOT NULL,
  `wallet_address` VARCHAR(42) NOT NULL,
  `nonce` VARCHAR(64) NOT NULL,
  `chain_id` BIGINT UNSIGNED NOT NULL,
  `contract_address` VARCHAR(42) NOT NULL,
  `message_text` TEXT NOT NULL,
  `message_sha256` CHAR(64) NOT NULL,
  `status` ENUM('pending', 'verified', 'expired', 'cancelled') NOT NULL DEFAULT 'pending',
  `expires_at` DATETIME NOT NULL,
  `verified_at` DATETIME NULL,
  `signature_sha256` CHAR(64) NULL,
  `request_ip` VARCHAR(45) NULL,
  `created_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`challenge_id`),
  UNIQUE KEY `uq_wallet_challenge_uuid` (`challenge_uuid`),
  UNIQUE KEY `uq_wallet_challenge_nonce` (`nonce`),
  KEY `idx_wallet_challenges_user_status` (`user_id`, `status`),
  KEY `idx_wallet_challenges_address` (`wallet_address`),
  KEY `idx_wallet_challenges_expires` (`expires_at`),
  CONSTRAINT `fk_wallet_challenges_user`
    FOREIGN KEY (`user_id`) REFERENCES `users` (`user_id`)
    ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS `blockchain_deployments` (
  `deployment_id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  `network_name` VARCHAR(64) NOT NULL,
  `chain_id` BIGINT UNSIGNED NOT NULL,
  `contract_name` VARCHAR(80) NOT NULL DEFAULT 'AuraTraceRegistry',
  `contract_address` VARCHAR(42) NOT NULL,
  `deployer_address` VARCHAR(42) NULL,
  `deployment_tx_hash` CHAR(66) NULL,
  `deployment_block_number` BIGINT UNSIGNED NULL,
  `deployment_block_hash` CHAR(66) NULL,
  `runtime_bytecode_hash` CHAR(64) NOT NULL,
  `abi_sha256` CHAR(64) NOT NULL,
  `is_active` TINYINT(1) NOT NULL DEFAULT 1,
  `reset_detected` TINYINT(1) NOT NULL DEFAULT 0,
  `verified_at` DATETIME NOT NULL,
  `notes` VARCHAR(255) NULL,
  `created_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`deployment_id`),
  KEY `idx_deployments_active` (`is_active`, `chain_id`),
  KEY `idx_deployments_address` (`contract_address`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS `wallet_governance_events` (
  `governance_event_id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  `event_uuid` CHAR(36) NOT NULL,
  `user_id` BIGINT UNSIGNED NOT NULL,
  `wallet_address` VARCHAR(42) NOT NULL,
  `action_type` ENUM(
    'wallet_linked',
    'challenge_verified',
    'role_tx_prepared',
    'role_tx_submitted',
    'role_authorized',
    'role_revocation_pending',
    'role_revoked',
    'wallet_unlinked',
    'mismatch_detected'
  ) NOT NULL,
  `intended_role` VARCHAR(40) NULL,
  `contract_address` VARCHAR(42) NULL,
  `chain_id` BIGINT UNSIGNED NULL,
  `actor_admin_id` BIGINT UNSIGNED NULL,
  `tx_hash` CHAR(66) NULL,
  `block_number` BIGINT UNSIGNED NULL,
  `block_hash` CHAR(66) NULL,
  `tx_status` ENUM(
    'recorded',
    'awaiting_signature',
    'submitted',
    'confirmed',
    'failed',
    'reconciliation_required'
  ) NOT NULL DEFAULT 'recorded',
  `error_message` TEXT NULL,
  `created_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`governance_event_id`),
  UNIQUE KEY `uq_wallet_gov_event_uuid` (`event_uuid`),
  KEY `idx_wallet_gov_user` (`user_id`, `created_at`),
  KEY `idx_wallet_gov_tx` (`tx_hash`),
  CONSTRAINT `fk_wallet_gov_user`
    FOREIGN KEY (`user_id`) REFERENCES `users` (`user_id`)
    ON DELETE CASCADE ON UPDATE CASCADE,
  CONSTRAINT `fk_wallet_gov_admin`
    FOREIGN KEY (`actor_admin_id`) REFERENCES `users` (`user_id`)
    ON DELETE SET NULL ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

ALTER TABLE `blockchain_transactions`
  MODIFY COLUMN `tx_status` ENUM(
    'pending',
    'blocked_prerequisites',
    'awaiting_signature',
    'submitted',
    'confirmed',
    'failed',
    'reconciliation_required'
  ) NOT NULL DEFAULT 'pending',
  ADD COLUMN `target_function` VARCHAR(80) NULL AFTER `event_type`,
  ADD COLUMN `signer_user_id` BIGINT UNSIGNED NULL AFTER `data_hash`,
  ADD COLUMN `signer_address` VARCHAR(42) NULL AFTER `signer_user_id`,
  ADD COLUMN `unsigned_payload_json` JSON NULL AFTER `signer_address`,
  ADD COLUMN `integrity_verified` TINYINT(1) NOT NULL DEFAULT 0 AFTER `unsigned_payload_json`,
  ADD COLUMN `integrity_checked_at` DATETIME NULL AFTER `integrity_verified`,
  ADD COLUMN `block_hash` CHAR(66) NULL AFTER `block_number`,
  ADD COLUMN `gas_used` BIGINT UNSIGNED NULL AFTER `block_hash`,
  ADD COLUMN `nonce_used` BIGINT UNSIGNED NULL AFTER `gas_used`,
  ADD COLUMN `receipt_json` JSON NULL AFTER `nonce_used`,
  ADD COLUMN `chain_id` BIGINT UNSIGNED NULL AFTER `contract_address`,
  ADD COLUMN `deployment_block_hash` CHAR(66) NULL AFTER `chain_id`,
  ADD COLUMN `submitted_at` DATETIME NULL AFTER `tx_status`,
  ADD COLUMN `reconciled_at` DATETIME NULL AFTER `confirmed_at`,
  ADD COLUMN `retry_count` INT UNSIGNED NOT NULL DEFAULT 0 AFTER `error_message`,
  ADD KEY `idx_btx_signer` (`signer_user_id`),
  ADD KEY `idx_btx_block_hash` (`block_hash`),
  ADD CONSTRAINT `fk_btx_signer_user`
    FOREIGN KEY (`signer_user_id`) REFERENCES `users` (`user_id`)
    ON DELETE SET NULL ON UPDATE CASCADE;
