-- Migration 003: Add `session_version` to `users` for stateless session revocation across suspend/reactivate cycles
-- Safe & non-destructive: preserves all existing user rows and defaults version to 1.

ALTER TABLE `users`
  ADD COLUMN `session_version` INT UNSIGNED NOT NULL DEFAULT 1 AFTER `approved_at`;
