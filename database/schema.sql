-- AURA TRACE — Normalized Relational Database Schema (MySQL 8.4 LTS, Port 3307)
-- Safe & repeatable: uses IF NOT EXISTS only; no DROP DATABASE or destructive statements.

CREATE DATABASE IF NOT EXISTS `auratrace`
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_unicode_ci;

USE `auratrace`;

-- 1. users: Supply-chain stakeholders & system administrators (consumers do not require accounts)
CREATE TABLE IF NOT EXISTS `users` (
  `user_id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  `full_name` VARCHAR(120) NOT NULL,
  `email` VARCHAR(160) NOT NULL,
  `phone` VARCHAR(20) NULL,
  `role` ENUM(
    'administrator',
    'farmer_collector',
    'transporter',
    'processor',
    'quality_inspector',
    'manufacturer'
  ) NOT NULL,
  `organization_name` VARCHAR(160) NULL,
  `license_number` VARCHAR(80) NULL,
  `wallet_address` VARCHAR(42) NULL,
  `wallet_ownership_verified` TINYINT(1) NOT NULL DEFAULT 0,
  `wallet_verified_at` DATETIME NULL,
  `wallet_governance_state` ENUM(
    'unlinked',
    'linked_unverified',
    'ownership_verified',
    'role_pending',
    'role_authorized',
    'revocation_pending',
    'revoked_or_mismatched'
  ) NOT NULL DEFAULT 'unlinked',
  `onchain_role_name` VARCHAR(40) NULL,
  `onchain_role_authorized` TINYINT(1) NOT NULL DEFAULT 0,
  `onchain_role_tx_hash` CHAR(66) NULL,
  `onchain_role_block_number` BIGINT UNSIGNED NULL,
  `onchain_role_synced_at` DATETIME NULL,
  `wallet_notes` VARCHAR(255) NULL,
  `password_hash` VARCHAR(255) NOT NULL,
  `is_active` TINYINT(1) NOT NULL DEFAULT 1,
  `approval_status` ENUM('pending', 'approved', 'rejected') NOT NULL DEFAULT 'pending',
  `approved_by` BIGINT UNSIGNED NULL,
  `approved_at` DATETIME NULL,
  `session_version` INT UNSIGNED NOT NULL DEFAULT 1,
  `created_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`user_id`),
  UNIQUE KEY `uq_users_email` (`email`),
  UNIQUE KEY `uq_users_wallet_address` (`wallet_address`),
  KEY `idx_users_role` (`role`),
  KEY `idx_users_active` (`is_active`),
  KEY `idx_users_approval_status` (`approval_status`),
  KEY `idx_users_wallet_state` (`wallet_governance_state`),
  CONSTRAINT `fk_users_approved_by`
    FOREIGN KEY (`approved_by`) REFERENCES `users` (`user_id`)
    ON DELETE SET NULL ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 2. herbs: Botanical species master catalog
CREATE TABLE IF NOT EXISTS `herbs` (
  `herb_id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  `herb_name` VARCHAR(120) NOT NULL,
  `botanical_name` VARCHAR(160) NOT NULL,
  `ayurvedic_part` VARCHAR(80) NOT NULL,
  `description` TEXT NULL,
  `standard_unit` ENUM('kg', 'g', 'ton') NOT NULL DEFAULT 'kg',
  `is_active` TINYINT(1) NOT NULL DEFAULT 1,
  `created_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`herb_id`),
  UNIQUE KEY `uq_herbs_botanical_name` (`botanical_name`),
  KEY `idx_herbs_name` (`herb_name`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 3. herb_batches: Traceable raw herb batches with original, processed, and remaining stock
CREATE TABLE IF NOT EXISTS `herb_batches` (
  `batch_id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  `batch_code` VARCHAR(64) NOT NULL,
  `herb_id` BIGINT UNSIGNED NOT NULL,
  `collector_id` BIGINT UNSIGNED NOT NULL,
  `current_custodian_id` BIGINT UNSIGNED NOT NULL,
  `original_quantity` DECIMAL(12, 3) NOT NULL,
  `processed_quantity` DECIMAL(12, 3) NOT NULL DEFAULT 0.000,
  `remaining_quantity` DECIMAL(12, 3) NOT NULL,
  `unit` ENUM('kg', 'g', 'ton') NOT NULL DEFAULT 'kg',
  `batch_status` ENUM(
    'collected',
    'in_transit',
    'processing',
    'qa_pending',
    'qa_passed',
    'qa_failed',
    'manufactured',
    'recalled'
  ) NOT NULL DEFAULT 'collected',
  `created_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`batch_id`),
  UNIQUE KEY `uq_herb_batches_code` (`batch_code`),
  KEY `idx_herb_batches_herb` (`herb_id`),
  KEY `idx_herb_batches_collector` (`collector_id`),
  KEY `idx_herb_batches_custodian` (`current_custodian_id`),
  KEY `idx_herb_batches_status` (`batch_status`),
  CONSTRAINT `fk_herb_batches_herb`
    FOREIGN KEY (`herb_id`) REFERENCES `herbs` (`herb_id`)
    ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_herb_batches_collector`
    FOREIGN KEY (`collector_id`) REFERENCES `users` (`user_id`)
    ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_herb_batches_custodian`
    FOREIGN KEY (`current_custodian_id`) REFERENCES `users` (`user_id`)
    ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `chk_herb_batches_original_pos` CHECK (`original_quantity` > 0),
  CONSTRAINT `chk_herb_batches_processed_nonneg` CHECK (`processed_quantity` >= 0),
  CONSTRAINT `chk_herb_batches_remaining_nonneg` CHECK (`remaining_quantity` >= 0),
  CONSTRAINT `chk_herb_batches_stock_bounds` CHECK (`processed_quantity` <= `original_quantity` AND `remaining_quantity` <= `original_quantity`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 4. collection_records: Geo-tagged harvest / wild-collection events
CREATE TABLE IF NOT EXISTS `collection_records` (
  `collection_id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  `batch_id` BIGINT UNSIGNED NOT NULL,
  `collector_id` BIGINT UNSIGNED NOT NULL,
  `collection_type` ENUM('cultivated', 'wild_harvested') NOT NULL,
  `collection_date` DATETIME NOT NULL,
  `collection_quantity` DECIMAL(12, 3) NOT NULL,
  `unit` ENUM('kg', 'g', 'ton') NOT NULL DEFAULT 'kg',
  `latitude` DECIMAL(10, 7) NOT NULL,
  `longitude` DECIMAL(10, 7) NOT NULL,
  `location_accuracy_m` DECIMAL(10, 2) NULL,
  `location_capture_method` ENUM('gps', 'manual') NOT NULL,
  `location_captured_at` DATETIME NULL,
  `collection_region` VARCHAR(160) NOT NULL,
  `photo_path` VARCHAR(255) NULL,
  `notes` TEXT NULL,
  `record_hash` CHAR(64) NULL,
  `hash_schema_version` VARCHAR(16) NOT NULL DEFAULT '1.0',
  `created_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`collection_id`),
  KEY `idx_collection_batch` (`batch_id`),
  KEY `idx_collection_collector` (`collector_id`),
  KEY `idx_collection_method` (`location_capture_method`),
  KEY `idx_collection_date` (`collection_date`),
  CONSTRAINT `fk_collection_batch`
    FOREIGN KEY (`batch_id`) REFERENCES `herb_batches` (`batch_id`)
    ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_collection_collector`
    FOREIGN KEY (`collector_id`) REFERENCES `users` (`user_id`)
    ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `chk_collection_qty_pos` CHECK (`collection_quantity` > 0),
  CONSTRAINT `chk_collection_lat` CHECK (`latitude` BETWEEN -90.0000000 AND 90.0000000),
  CONSTRAINT `chk_collection_lng` CHECK (`longitude` BETWEEN -180.0000000 AND 180.0000000),
  CONSTRAINT `chk_collection_accuracy` CHECK (`location_accuracy_m` IS NULL OR `location_accuracy_m` >= 0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 5. custody_transfers: Append-only supply chain custody transfer history
CREATE TABLE IF NOT EXISTS `custody_transfers` (
  `transfer_id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  `batch_id` BIGINT UNSIGNED NOT NULL,
  `event_uuid` CHAR(36) NULL,
  `from_user_id` BIGINT UNSIGNED NOT NULL,
  `to_user_id` BIGINT UNSIGNED NOT NULL,
  `transfer_stage` ENUM(
    'collection_to_transport',
    'transport_to_processor',
    'processor_to_qa',
    'qa_to_manufacturer',
    'processor_to_manufacturer',
    'storage_handoff'
  ) NOT NULL,
  `transferred_quantity` DECIMAL(12, 3) NOT NULL,
  `unit` ENUM('kg', 'g', 'ton') NOT NULL DEFAULT 'kg',
  `handover_region` VARCHAR(160) NULL,
  `transfer_latitude` DECIMAL(10, 7) NULL,
  `transfer_longitude` DECIMAL(10, 7) NULL,
  `location_accuracy_m` DECIMAL(10, 2) NULL,
  `location_capture_method` ENUM('gps', 'manual') NOT NULL DEFAULT 'manual',
  `location_captured_at` DATETIME NULL,
  `transport_vehicle` VARCHAR(80) NULL,
  `dispatch_time` DATETIME NOT NULL,
  `received_time` DATETIME NULL,
  `transfer_status` ENUM('initiated', 'in_transit', 'received', 'disputed', 'cancelled') NOT NULL DEFAULT 'initiated',
  `remarks` TEXT NULL,
  `decision_reason` TEXT NULL,
  `decided_by` BIGINT UNSIGNED NULL,
  `decided_at` DATETIME NULL,
  `record_hash` CHAR(64) NULL,
  `hash_schema_version` VARCHAR(16) NOT NULL DEFAULT '1.0',
  `created_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`transfer_id`),
  UNIQUE KEY `uq_transfer_event_uuid` (`event_uuid`),
  KEY `idx_transfer_batch` (`batch_id`),
  KEY `idx_transfer_from` (`from_user_id`),
  KEY `idx_transfer_to` (`to_user_id`),
  KEY `idx_transfer_status` (`transfer_status`),
  KEY `idx_transfer_decided_by` (`decided_by`),
  CONSTRAINT `fk_transfer_batch`
    FOREIGN KEY (`batch_id`) REFERENCES `herb_batches` (`batch_id`)
    ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_transfer_from_user`
    FOREIGN KEY (`from_user_id`) REFERENCES `users` (`user_id`)
    ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT `fk_transfer_to_user`
    FOREIGN KEY (`to_user_id`) REFERENCES `users` (`user_id`)
    ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT `fk_transfer_decided_by`
    FOREIGN KEY (`decided_by`) REFERENCES `users` (`user_id`)
    ON DELETE SET NULL ON UPDATE CASCADE,
  CONSTRAINT `chk_transfer_distinct_actors` CHECK (`from_user_id` <> `to_user_id`),
  CONSTRAINT `chk_transfer_qty_pos` CHECK (`transferred_quantity` > 0),
  CONSTRAINT `chk_transfer_lat` CHECK (`transfer_latitude` IS NULL OR `transfer_latitude` BETWEEN -90.0000000 AND 90.0000000),
  CONSTRAINT `chk_transfer_lng` CHECK (`transfer_longitude` IS NULL OR `transfer_longitude` BETWEEN -180.0000000 AND 180.0000000),
  CONSTRAINT `chk_transfer_accuracy` CHECK (`location_accuracy_m` IS NULL OR `location_accuracy_m` >= 0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 6. processing_records: Cleaning, drying, grinding, and extraction logs
CREATE TABLE IF NOT EXISTS `processing_records` (
  `processing_id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  `batch_id` BIGINT UNSIGNED NOT NULL,
  `event_uuid` CHAR(36) NULL,
  `processor_id` BIGINT UNSIGNED NOT NULL,
  `process_type` ENUM(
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
  `input_quantity` DECIMAL(12, 3) NOT NULL,
  `output_quantity` DECIMAL(12, 3) NOT NULL,
  `weight_reduction` DECIMAL(12, 3) NULL,
  `yield_pct` DECIMAL(6, 2) NULL,
  `unit` ENUM('kg', 'g', 'ton') NOT NULL DEFAULT 'kg',
  `moisture_before_pct` DECIMAL(5, 2) NULL,
  `moisture_after_pct` DECIMAL(5, 2) NULL,
  `facility_location` VARCHAR(160) NOT NULL,
  `loss_reason` VARCHAR(255) NULL,
  `equipment_notes` VARCHAR(255) NULL,
  `started_at` DATETIME NULL,
  `processed_at` DATETIME NOT NULL,
  `notes` TEXT NULL,
  `photo_path` VARCHAR(255) NULL,
  `photo_sha256` CHAR(64) NULL,
  `record_hash` CHAR(64) NULL,
  `hash_schema_version` VARCHAR(16) NOT NULL DEFAULT '1.0',
  `created_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`processing_id`),
  UNIQUE KEY `uq_processing_event_uuid` (`event_uuid`),
  KEY `idx_processing_batch` (`batch_id`),
  KEY `idx_processing_processor` (`processor_id`),
  KEY `idx_processing_date` (`processed_at`),
  CONSTRAINT `fk_processing_batch`
    FOREIGN KEY (`batch_id`) REFERENCES `herb_batches` (`batch_id`)
    ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_processing_processor`
    FOREIGN KEY (`processor_id`) REFERENCES `users` (`user_id`)
    ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `chk_processing_input_pos` CHECK (`input_quantity` > 0),
  CONSTRAINT `chk_processing_output_bounds` CHECK (`output_quantity` > 0 AND `output_quantity` <= `input_quantity`),
  CONSTRAINT `chk_processing_weight_reduction` CHECK (`weight_reduction` IS NULL OR (`weight_reduction` >= 0 AND `weight_reduction` < `input_quantity`)),
  CONSTRAINT `chk_processing_yield_pct` CHECK (`yield_pct` IS NULL OR (`yield_pct` > 0 AND `yield_pct` <= 100)),
  CONSTRAINT `chk_processing_moisture_before` CHECK (`moisture_before_pct` IS NULL OR (`moisture_before_pct` >= 0 AND `moisture_before_pct` <= 100)),
  CONSTRAINT `chk_processing_moisture` CHECK (`moisture_after_pct` IS NULL OR (`moisture_after_pct` >= 0 AND `moisture_after_pct` <= 100))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 7. quality_reports: Laboratory QA inspection & purity test results
CREATE TABLE IF NOT EXISTS `quality_reports` (
  `report_id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  `batch_id` BIGINT UNSIGNED NOT NULL,
  `event_uuid` CHAR(36) NULL,
  `inspector_id` BIGINT UNSIGNED NOT NULL,
  `report_code` VARCHAR(64) NOT NULL,
  `laboratory_name` VARCHAR(160) NULL,
  `specification_reference` VARCHAR(160) NULL,
  `acceptance_criteria` VARCHAR(255) NULL,
  `moisture_pct` DECIMAL(5, 2) NULL,
  `ash_content_pct` DECIMAL(5, 2) NULL,
  `heavy_metals_ppm` DECIMAL(8, 3) NULL,
  `foreign_matter_pct` DECIMAL(5, 2) NULL,
  `pesticide_residue_pass` TINYINT(1) NOT NULL DEFAULT 1,
  `microbial_pass` TINYINT(1) NOT NULL DEFAULT 1,
  `visual_adulteration_pass` TINYINT(1) NOT NULL DEFAULT 1,
  `overall_status` ENUM('pending', 'passed', 'failed', 'conditional') NOT NULL DEFAULT 'pending',
  `certificate_path` VARCHAR(255) NULL,
  `certificate_sha256` CHAR(64) NULL,
  `tested_at` DATETIME NOT NULL,
  `remarks` TEXT NULL,
  `record_hash` CHAR(64) NULL,
  `hash_schema_version` VARCHAR(16) NOT NULL DEFAULT '1.0',
  `created_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`report_id`),
  UNIQUE KEY `uq_quality_report_code` (`report_code`),
  UNIQUE KEY `uq_quality_event_uuid` (`event_uuid`),
  KEY `idx_quality_batch` (`batch_id`),
  KEY `idx_quality_inspector` (`inspector_id`),
  KEY `idx_quality_status` (`overall_status`),
  CONSTRAINT `fk_quality_batch`
    FOREIGN KEY (`batch_id`) REFERENCES `herb_batches` (`batch_id`)
    ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_quality_inspector`
    FOREIGN KEY (`inspector_id`) REFERENCES `users` (`user_id`)
    ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `chk_quality_moisture` CHECK (`moisture_pct` IS NULL OR (`moisture_pct` >= 0 AND `moisture_pct` <= 100)),
  CONSTRAINT `chk_quality_ash` CHECK (`ash_content_pct` IS NULL OR (`ash_content_pct` >= 0 AND `ash_content_pct` <= 100)),
  CONSTRAINT `chk_quality_metals` CHECK (`heavy_metals_ppm` IS NULL OR `heavy_metals_ppm` >= 0),
  CONSTRAINT `chk_quality_foreign_matter` CHECK (`foreign_matter_pct` IS NULL OR (`foreign_matter_pct` >= 0 AND `foreign_matter_pct` <= 100))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 8. products: Final Ayurvedic formulations created by manufacturers
CREATE TABLE IF NOT EXISTS `products` (
  `product_id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  `product_code` VARCHAR(64) NOT NULL,
  `event_uuid` CHAR(36) NULL,
  `product_name` VARCHAR(160) NOT NULL,
  `product_description` TEXT NULL,
  `formulation_type` VARCHAR(80) NOT NULL,
  `manufacturer_id` BIGINT UNSIGNED NOT NULL,
  `facility_reference` VARCHAR(160) NULL,
  `production_reference` VARCHAR(80) NULL,
  `batch_size` DECIMAL(12, 3) NOT NULL,
  `output_quantity` DECIMAL(12, 3) NULL,
  `output_unit` ENUM('kg', 'g', 'ton', 'units', 'bottles', 'jars', 'pouches', 'packs') NULL,
  `package_count` INT UNSIGNED NULL,
  `net_quantity_per_package` DECIMAL(12, 3) NULL,
  `net_package_unit` VARCHAR(16) NULL,
  `manufacturing_loss` DECIMAL(12, 3) NULL,
  `packaging_info` VARCHAR(255) NULL,
  `batch_unit` ENUM('kg', 'g', 'units', 'bottles') NOT NULL DEFAULT 'units',
  `manufacture_date` DATE NOT NULL,
  `manufactured_at` DATETIME NULL,
  `expiry_date` DATE NOT NULL,
  `product_status` ENUM('draft', 'manufactured', 'qa_approved', 'released', 'recalled') NOT NULL DEFAULT 'manufactured',
  `formulation_notes` TEXT NULL,
  `photo_path` VARCHAR(255) NULL,
  `photo_sha256` CHAR(64) NULL,
  `record_hash` CHAR(64) NULL,
  `hash_schema_version` VARCHAR(16) NOT NULL DEFAULT '1.0',
  `created_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`product_id`),
  UNIQUE KEY `uq_products_code` (`product_code`),
  UNIQUE KEY `uq_products_event_uuid` (`event_uuid`),
  KEY `idx_products_manufacturer` (`manufacturer_id`),
  KEY `idx_products_status` (`product_status`),
  CONSTRAINT `fk_products_manufacturer`
    FOREIGN KEY (`manufacturer_id`) REFERENCES `users` (`user_id`)
    ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `chk_products_batch_size_pos` CHECK (`batch_size` > 0),
  CONSTRAINT `chk_products_output_pos` CHECK (`output_quantity` IS NULL OR `output_quantity` > 0),
  CONSTRAINT `chk_products_pkg_count_pos` CHECK (`package_count` IS NULL OR `package_count` > 0),
  CONSTRAINT `chk_products_net_pkg_pos` CHECK (`net_quantity_per_package` IS NULL OR `net_quantity_per_package` > 0),
  CONSTRAINT `chk_products_mfg_loss_nonneg` CHECK (`manufacturing_loss` IS NULL OR `manufacturing_loss` >= 0),
  CONSTRAINT `chk_products_expiry_after_mfg` CHECK (`expiry_date` > `manufacture_date`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 9. product_ingredients: Many-to-many linkage supporting multiple herb batches per formulation
CREATE TABLE IF NOT EXISTS `product_ingredients` (
  `ingredient_id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  `product_id` BIGINT UNSIGNED NOT NULL,
  `batch_id` BIGINT UNSIGNED NOT NULL,
  `quantity_used` DECIMAL(12, 3) NOT NULL,
  `unit` ENUM('kg', 'g', 'ton') NOT NULL DEFAULT 'kg',
  `processing_id` BIGINT UNSIGNED NULL,
  `quality_report_id` BIGINT UNSIGNED NULL,
  `percentage_share` DECIMAL(5, 2) NULL,
  `created_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`ingredient_id`),
  UNIQUE KEY `uq_product_ingredient_pair` (`product_id`, `batch_id`),
  KEY `idx_ingredient_batch` (`batch_id`),
  KEY `idx_ingredient_processing` (`processing_id`),
  KEY `idx_ingredient_quality_report` (`quality_report_id`),
  CONSTRAINT `fk_ingredient_product`
    FOREIGN KEY (`product_id`) REFERENCES `products` (`product_id`)
    ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_ingredient_batch`
    FOREIGN KEY (`batch_id`) REFERENCES `herb_batches` (`batch_id`)
    ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_ingredient_processing`
    FOREIGN KEY (`processing_id`) REFERENCES `processing_records` (`processing_id`)
    ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_ingredient_quality_report`
    FOREIGN KEY (`quality_report_id`) REFERENCES `quality_reports` (`report_id`)
    ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `chk_ingredient_qty_pos` CHECK (`quantity_used` > 0),
  CONSTRAINT `chk_ingredient_share` CHECK (`percentage_share` IS NULL OR (`percentage_share` > 0 AND `percentage_share` <= 100))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 10. blockchain_transactions: On-chain transaction & hash registry (nullable tx_hash until confirmed)
CREATE TABLE IF NOT EXISTS `blockchain_transactions` (
  `tx_record_id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  `event_uuid` CHAR(36) NOT NULL,
  `entity_type` ENUM(
    'herb_batch',
    'collection_record',
    'custody_transfer',
    'processing_record',
    'quality_report',
    'product'
  ) NOT NULL,
  `entity_id` BIGINT UNSIGNED NOT NULL,
  `batch_code` VARCHAR(64) NULL,
  `event_type` VARCHAR(80) NOT NULL,
  `target_function` VARCHAR(80) NULL,
  `data_hash` CHAR(64) NOT NULL,
  `signer_user_id` BIGINT UNSIGNED NULL,
  `signer_address` VARCHAR(42) NULL,
  `unsigned_payload_json` JSON NULL,
  `integrity_verified` TINYINT(1) NOT NULL DEFAULT 0,
  `integrity_checked_at` DATETIME NULL,
  `tx_hash` CHAR(66) NULL,
  `block_number` BIGINT UNSIGNED NULL,
  `block_hash` CHAR(66) NULL,
  `gas_used` BIGINT UNSIGNED NULL,
  `nonce_used` BIGINT UNSIGNED NULL,
  `receipt_json` JSON NULL,
  `contract_address` VARCHAR(42) NULL,
  `chain_id` BIGINT UNSIGNED NULL,
  `deployment_block_hash` CHAR(66) NULL,
  `tx_status` ENUM(
    'pending',
    'blocked_prerequisites',
    'awaiting_signature',
    'submitted',
    'confirmed',
    'failed',
    'reconciliation_required'
  ) NOT NULL DEFAULT 'pending',
  `submitted_at` DATETIME NULL,
  `confirmed_at` DATETIME NULL,
  `reconciled_at` DATETIME NULL,
  `error_message` TEXT NULL,
  `retry_count` INT UNSIGNED NOT NULL DEFAULT 0,
  `created_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`tx_record_id`),
  UNIQUE KEY `uq_btx_event_uuid` (`event_uuid`),
  UNIQUE KEY `uq_btx_tx_hash` (`tx_hash`),
  KEY `idx_btx_entity` (`entity_type`, `entity_id`),
  KEY `idx_btx_batch_code` (`batch_code`),
  KEY `idx_btx_status` (`tx_status`),
  KEY `idx_btx_signer` (`signer_user_id`),
  KEY `idx_btx_block_hash` (`block_hash`),
  CONSTRAINT `fk_btx_signer_user`
    FOREIGN KEY (`signer_user_id`) REFERENCES `users` (`user_id`)
    ON DELETE SET NULL ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 13. wallet_challenges: Server-issued EIP-191 ownership verification challenges
CREATE TABLE IF NOT EXISTS `wallet_challenges` (
  `challenge_id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  `challenge_uuid` CHAR(36) NOT NULL,
  `user_id` BIGINT UNSIGNED NOT NULL,
  `wallet_address` VARCHAR(42) NOT NULL,
  `nonce` VARCHAR(64) NOT NULL,
  `chain_id` BIGINT UNSIGNED NOT NULL,
  `contract_address` VARCHAR(42) NOT NULL,
  `deployment_block_hash` CHAR(66) NULL,
  `runtime_bytecode_hash` CHAR(64) NULL,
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

-- 14. blockchain_deployments: Verified contract deployment & reset detection history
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

-- 15. wallet_governance_events: Wallet ownership & on-chain role lifecycle history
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

-- 11. qr_codes: Consumer-facing verification QR tokens, PNG/SVG integrity digests & active lifecycle
CREATE TABLE IF NOT EXISTS `qr_codes` (
  `qr_id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  `product_id` BIGINT UNSIGNED NOT NULL,
  `qr_token` VARCHAR(64) NOT NULL,
  `verification_url` VARCHAR(255) NOT NULL,
  `qr_image_path` VARCHAR(255) NOT NULL,
  `qr_svg_path` VARCHAR(255) NULL,
  `image_sha256` CHAR(64) NULL,
  `svg_sha256` CHAR(64) NULL,
  `created_by_user_id` BIGINT UNSIGNED NULL,
  `is_active` TINYINT(1) NOT NULL DEFAULT 1,
  `revoked_by_user_id` BIGINT UNSIGNED NULL,
  `revoked_at` DATETIME NULL,
  `revocation_reason` VARCHAR(255) NULL,
  `replaced_by_qr_id` BIGINT UNSIGNED NULL,
  `active_product_guard` BIGINT UNSIGNED GENERATED ALWAYS AS (CASE WHEN `is_active` = 1 THEN `product_id` ELSE NULL END) VIRTUAL,
  `scan_count` INT UNSIGNED NOT NULL DEFAULT 0,
  `last_scanned_at` DATETIME NULL,
  `created_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`qr_id`),
  UNIQUE KEY `uq_qr_token` (`qr_token`),
  UNIQUE KEY `uq_qr_active_product` (`active_product_guard`),
  KEY `idx_qr_product` (`product_id`),
  KEY `idx_qr_created_by` (`created_by_user_id`),
  CONSTRAINT `fk_qr_product`
    FOREIGN KEY (`product_id`) REFERENCES `products` (`product_id`)
    ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_qr_created_by`
    FOREIGN KEY (`created_by_user_id`) REFERENCES `users` (`user_id`)
    ON DELETE SET NULL ON UPDATE CASCADE,
  CONSTRAINT `fk_qr_revoked_by`
    FOREIGN KEY (`revoked_by_user_id`) REFERENCES `users` (`user_id`)
    ON DELETE SET NULL ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 12. audit_logs: Immutable system & verification activity log
CREATE TABLE IF NOT EXISTS `audit_logs` (
  `audit_id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  `actor_user_id` BIGINT UNSIGNED NULL,
  `action` VARCHAR(100) NOT NULL,
  `entity_type` VARCHAR(64) NOT NULL,
  `entity_id` BIGINT UNSIGNED NULL,
  `details_json` JSON NULL,
  `ip_address` VARCHAR(45) NULL,
  `created_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`audit_id`),
  KEY `idx_audit_actor` (`actor_user_id`),
  KEY `idx_audit_entity` (`entity_type`, `entity_id`),
  KEY `idx_audit_created` (`created_at`),
  CONSTRAINT `fk_audit_actor_user`
    FOREIGN KEY (`actor_user_id`) REFERENCES `users` (`user_id`)
    ON DELETE SET NULL ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 16. integrity_verifications: Auditable read-only integrity scan & verification run summaries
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
