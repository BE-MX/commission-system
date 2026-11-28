CREATE TABLE IF NOT EXISTS `customer_credentials` (
	`phone` text NOT NULL,
	`channel` text NOT NULL,
	`password_hash` text NOT NULL,
	`updated_at` text NOT NULL
);
--> statement-breakpoint
CREATE UNIQUE INDEX IF NOT EXISTS `customer_credentials_phone_channel` ON `customer_credentials` (`phone`,`channel`);--> statement-breakpoint
CREATE TABLE IF NOT EXISTS `password_attempts` (
	`key` text PRIMARY KEY NOT NULL,
	`bucket` integer NOT NULL,
	`attempts` integer NOT NULL
);

--> statement-breakpoint
DELETE FROM retail_sessions WHERE NOT EXISTS(SELECT 1 FROM app_metadata WHERE key='password-login-v1');
--> statement-breakpoint
DELETE FROM wholesale_sessions WHERE NOT EXISTS(SELECT 1 FROM app_metadata WHERE key='password-login-v1');
--> statement-breakpoint
INSERT OR IGNORE INTO app_metadata(key,value) VALUES('password-login-v1','ready');
