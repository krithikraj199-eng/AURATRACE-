-- Migration 008: Day 14 Ayurvedic product manufacturing, multi-herb lineage,
-- Processor-to-Manufacturer custody stage, and Day 13 QA specification metadata.

ALTER TABLE `quality_reports`
  ADD COLUMN `specification_reference` VARCHAR(160) NULL AFTER `laboratory_name`,
  ADD COLUMN `acceptance_criteria` VARCHAR(255) NULL AFTER `specification_reference`;

ALTER TABLE `custody_transfers`
  MODIFY COLUMN `transfer_stage` ENUM(
    'collection_to_transport',
    'transport_to_processor',
    'processor_to_qa',
    'qa_to_manufacturer',
    'processor_to_manufacturer',
    'storage_handoff'
  ) NOT NULL;

ALTER TABLE `products`
  ADD COLUMN `event_uuid` CHAR(36) NULL AFTER `product_code`,
  ADD COLUMN `product_description` TEXT NULL AFTER `product_name`,
  ADD COLUMN `facility_reference` VARCHAR(160) NULL AFTER `manufacturer_id`,
  ADD COLUMN `production_reference` VARCHAR(80) NULL AFTER `facility_reference`,
  ADD COLUMN `output_quantity` DECIMAL(12, 3) NULL AFTER `batch_size`,
  ADD COLUMN `output_unit` ENUM('kg', 'g', 'ton', 'units', 'bottles', 'jars', 'pouches', 'packs') NULL AFTER `output_quantity`,
  ADD COLUMN `package_count` INT UNSIGNED NULL AFTER `output_unit`,
  ADD COLUMN `net_quantity_per_package` DECIMAL(12, 3) NULL AFTER `package_count`,
  ADD COLUMN `net_package_unit` VARCHAR(16) NULL AFTER `net_quantity_per_package`,
  ADD COLUMN `manufacturing_loss` DECIMAL(12, 3) NULL AFTER `net_package_unit`,
  ADD COLUMN `packaging_info` VARCHAR(255) NULL AFTER `manufacturing_loss`,
  ADD COLUMN `manufactured_at` DATETIME NULL AFTER `manufacture_date`,
  ADD COLUMN `photo_path` VARCHAR(255) NULL AFTER `formulation_notes`,
  ADD COLUMN `photo_sha256` CHAR(64) NULL AFTER `photo_path`,
  ADD COLUMN `hash_schema_version` VARCHAR(16) NOT NULL DEFAULT '1.0' AFTER `record_hash`,
  ADD UNIQUE KEY `uq_products_event_uuid` (`event_uuid`),
  ADD CONSTRAINT `chk_products_output_pos` CHECK (`output_quantity` IS NULL OR `output_quantity` > 0),
  ADD CONSTRAINT `chk_products_pkg_count_pos` CHECK (`package_count` IS NULL OR `package_count` > 0),
  ADD CONSTRAINT `chk_products_net_pkg_pos` CHECK (`net_quantity_per_package` IS NULL OR `net_quantity_per_package` > 0),
  ADD CONSTRAINT `chk_products_mfg_loss_nonneg` CHECK (`manufacturing_loss` IS NULL OR `manufacturing_loss` >= 0);

ALTER TABLE `product_ingredients`
  ADD COLUMN `processing_id` BIGINT UNSIGNED NULL AFTER `unit`,
  ADD COLUMN `quality_report_id` BIGINT UNSIGNED NULL AFTER `processing_id`,
  ADD KEY `idx_ingredient_processing` (`processing_id`),
  ADD KEY `idx_ingredient_quality_report` (`quality_report_id`),
  ADD CONSTRAINT `fk_ingredient_processing`
    FOREIGN KEY (`processing_id`) REFERENCES `processing_records` (`processing_id`)
    ON DELETE RESTRICT ON UPDATE CASCADE,
  ADD CONSTRAINT `fk_ingredient_quality_report`
    FOREIGN KEY (`quality_report_id`) REFERENCES `quality_reports` (`report_id`)
    ON DELETE RESTRICT ON UPDATE CASCADE;
