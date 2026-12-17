-- Migration 011: Day 19 QR Code Governance, Integrity Digests & Active Uniqueness Guard

ALTER TABLE `qr_codes`
  ADD COLUMN `qr_svg_path` VARCHAR(255) NULL AFTER `qr_image_path`,
  ADD COLUMN `image_sha256` CHAR(64) NULL AFTER `qr_svg_path`,
  ADD COLUMN `svg_sha256` CHAR(64) NULL AFTER `image_sha256`,
  ADD COLUMN `created_by_user_id` BIGINT UNSIGNED NULL AFTER `svg_sha256`,
  ADD COLUMN `revoked_by_user_id` BIGINT UNSIGNED NULL AFTER `is_active`,
  ADD COLUMN `revoked_at` DATETIME NULL AFTER `revoked_by_user_id`,
  ADD COLUMN `revocation_reason` VARCHAR(255) NULL AFTER `revoked_at`,
  ADD COLUMN `replaced_by_qr_id` BIGINT UNSIGNED NULL AFTER `revocation_reason`,
  ADD COLUMN `active_product_guard` BIGINT UNSIGNED GENERATED ALWAYS AS (CASE WHEN `is_active` = 1 THEN `product_id` ELSE NULL END) VIRTUAL AFTER `replaced_by_qr_id`,
  ADD UNIQUE KEY `uq_qr_active_product` (`active_product_guard`),
  ADD KEY `idx_qr_created_by` (`created_by_user_id`),
  ADD KEY `idx_qr_revoked_by` (`revoked_by_user_id`);

ALTER TABLE `qr_codes`
  ADD CONSTRAINT `fk_qr_created_by` FOREIGN KEY (`created_by_user_id`) REFERENCES `users` (`user_id`) ON DELETE SET NULL ON UPDATE CASCADE,
  ADD CONSTRAINT `fk_qr_revoked_by` FOREIGN KEY (`revoked_by_user_id`) REFERENCES `users` (`user_id`) ON DELETE SET NULL ON UPDATE CASCADE;
