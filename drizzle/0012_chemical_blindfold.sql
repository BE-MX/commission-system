CREATE TABLE `aftersales` (
	`id` text PRIMARY KEY NOT NULL,
	`order_id` integer NOT NULL,
	`owner_phone` text NOT NULL,
	`channel` text NOT NULL,
	`kind` text NOT NULL,
	`reason` text NOT NULL,
	`status` text DEFAULT '待处理' NOT NULL,
	`reply` text DEFAULT '' NOT NULL,
	`return_tracking` text DEFAULT '' NOT NULL,
	`created_at` text NOT NULL,
	`updated_at` text NOT NULL
);
--> statement-breakpoint
CREATE UNIQUE INDEX `one_active_aftersale` ON `aftersales` (`order_id`) WHERE status IN ('待处理','待寄回','待收货','处理中');--> statement-breakpoint
CREATE TABLE `commission_settlements` (
	`id` text PRIMARY KEY NOT NULL,
	`referral_id` integer NOT NULL,
	`amount` real NOT NULL,
	`reference` text NOT NULL,
	`created_at` text NOT NULL
);
--> statement-breakpoint
CREATE UNIQUE INDEX `commission_settlements_referral_id_unique` ON `commission_settlements` (`referral_id`);--> statement-breakpoint
CREATE TABLE `customer_addresses` (
	`id` text PRIMARY KEY NOT NULL,
	`owner_phone` text NOT NULL,
	`channel` text NOT NULL,
	`recipient` text NOT NULL,
	`phone` text NOT NULL,
	`address` text NOT NULL,
	`content_key` text NOT NULL,
	`updated_at` text NOT NULL
);
--> statement-breakpoint
CREATE UNIQUE INDEX `address_content_owner` ON `customer_addresses` (`owner_phone`,`channel`,`content_key`);--> statement-breakpoint
CREATE TABLE `material_assets` (
	`id` text PRIMARY KEY NOT NULL,
	`product_id` integer,
	`kind` text NOT NULL,
	`title` text NOT NULL,
	`url` text DEFAULT '' NOT NULL,
	`content` text DEFAULT '' NOT NULL,
	`min_level` text DEFAULT 'retail' NOT NULL,
	`access` text DEFAULT 'members' NOT NULL,
	`status` text DEFAULT 'active' NOT NULL,
	`created_at` text NOT NULL
);
--> statement-breakpoint
CREATE TABLE `order_receipts` (
	`order_id` integer PRIMARY KEY NOT NULL,
	`reference` text NOT NULL,
	`amount` real NOT NULL,
	`created_at` text NOT NULL
);
--> statement-breakpoint
CREATE TABLE `promotion_claims` (
	`id` text PRIMARY KEY NOT NULL,
	`promotion_id` integer NOT NULL,
	`owner_phone` text NOT NULL,
	`channel` text NOT NULL,
	`order_id` integer,
	`status` text DEFAULT 'unused' NOT NULL,
	`created_at` text NOT NULL
);
--> statement-breakpoint
CREATE UNIQUE INDEX `claim_once_per_customer` ON `promotion_claims` (`promotion_id`,`owner_phone`,`channel`);--> statement-breakpoint
CREATE TABLE `promotion_rules` (
	`promotion_id` integer PRIMARY KEY NOT NULL,
	`min_amount` real NOT NULL,
	`channel` text DEFAULT 'retail' NOT NULL
);
--> statement-breakpoint
CREATE TABLE `referral_visits` (
	`id` text PRIMARY KEY NOT NULL,
	`code` text NOT NULL,
	`owner_name` text NOT NULL,
	`visitor_phone` text NOT NULL,
	`channel` text NOT NULL,
	`created_at` text NOT NULL
);
--> statement-breakpoint
CREATE TABLE `store_settings` (
	`key` text PRIMARY KEY NOT NULL,
	`value` text NOT NULL
);
--> statement-breakpoint
ALTER TABLE `orders` ADD `shipping_json` text DEFAULT '{}' NOT NULL;--> statement-breakpoint
ALTER TABLE `orders` ADD `inventory_released` integer DEFAULT 0 NOT NULL;--> statement-breakpoint
ALTER TABLE `orders` ADD `stock_reserved` integer DEFAULT 1 NOT NULL;--> statement-breakpoint
ALTER TABLE `orders` ADD `has_unpriced` integer DEFAULT 0 NOT NULL;--> statement-breakpoint
ALTER TABLE `orders` ADD `subtotal` real DEFAULT 0 NOT NULL;--> statement-breakpoint
ALTER TABLE `orders` ADD `discount` real DEFAULT 0 NOT NULL;--> statement-breakpoint
ALTER TABLE `orders` ADD `promotion_claim_id` text DEFAULT '' NOT NULL;