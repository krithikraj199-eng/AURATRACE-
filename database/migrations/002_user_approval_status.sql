-- Migration 002: Add stakeholder approval workflow columns to `users`
-- Safe & non-destructive: preserves all existing users rows and adds approval tracking.
-- Default is 'pending' (fail-closed) so public registrations require admin approval before login.

ALTER TABLE `users`
  ADD COLUMN `approval_status` ENUM('pending', 'approved', 'rejected') NOT NULL DEFAULT 'pending' AFTER `is_active`,
  ADD COLUMN `approved_by` BIGINT UNSIGNED NULL AFTER `approval_status`,
  ADD COLUMN `approved_at` DATETIME NULL AFTER `approved_by`,
  ADD KEY `idx_users_approval_status` (`approval_status`),
  ADD CONSTRAINT `fk_users_approved_by`
    FOREIGN KEY (`approved_by`) REFERENCES `users` (`user_id`)
    ON DELETE SET NULL ON UPDATE CASCADE;
