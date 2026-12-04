CREATE TABLE `order_refunds` (
	`order_id` integer PRIMARY KEY NOT NULL,
	`reference` text NOT NULL,
	`amount` real NOT NULL,
	`created_at` text NOT NULL
);
--> statement-breakpoint
ALTER TABLE `sales_people` ADD `contact_verified` integer DEFAULT 0 NOT NULL;
--> statement-breakpoint
DROP TRIGGER IF EXISTS order_item_stock_guard;
--> statement-breakpoint
CREATE TRIGGER order_item_stock_guard BEFORE INSERT ON order_items BEGIN SELECT CASE WHEN NEW.quantity<=0 OR NEW.quantity<>CAST(NEW.quantity AS INTEGER) OR NOT EXISTS(SELECT 1 FROM products WHERE id=NEW.product_id AND status='active') OR EXISTS(SELECT 1 FROM orders WHERE id=NEW.order_id AND stock_reserved=1 AND NOT EXISTS(SELECT 1 FROM products WHERE id=NEW.product_id AND stock>=NEW.quantity)) THEN RAISE(ABORT,'INSUFFICIENT_STOCK') END; END;
--> statement-breakpoint
DROP TRIGGER IF EXISTS order_item_stock_deduct;
--> statement-breakpoint
CREATE TRIGGER order_item_stock_deduct AFTER INSERT ON order_items WHEN (SELECT stock_reserved FROM orders WHERE id=NEW.order_id)=1 BEGIN UPDATE products SET stock=stock-NEW.quantity WHERE id=NEW.product_id; END;
--> statement-breakpoint
DROP TRIGGER IF EXISTS confirm_stock_guard;
--> statement-breakpoint
CREATE TRIGGER IF NOT EXISTS confirm_stock_guard BEFORE UPDATE OF stock_reserved ON orders WHEN OLD.stock_reserved=0 AND NEW.stock_reserved=1 BEGIN SELECT CASE WHEN NEW.inventory_released=1 OR EXISTS(SELECT 1 FROM order_items i LEFT JOIN products p ON p.id=i.product_id WHERE i.order_id=NEW.id GROUP BY i.product_id HAVING p.id IS NULL OR p.status<>'active' OR p.stock<SUM(i.quantity)) THEN RAISE(ABORT,'INSUFFICIENT_STOCK') END; END;
--> statement-breakpoint
DROP TRIGGER IF EXISTS confirm_stock_deduct;
--> statement-breakpoint
CREATE TRIGGER IF NOT EXISTS confirm_stock_deduct AFTER UPDATE OF stock_reserved ON orders WHEN OLD.stock_reserved=0 AND NEW.stock_reserved=1 BEGIN UPDATE products SET stock=stock-(SELECT SUM(quantity) FROM order_items WHERE order_id=NEW.id AND product_id=products.id) WHERE id IN(SELECT product_id FROM order_items WHERE order_id=NEW.id); END;
--> statement-breakpoint
DROP TRIGGER IF EXISTS restore_cancelled_inventory;
--> statement-breakpoint
CREATE TRIGGER restore_cancelled_inventory AFTER UPDATE OF inventory_released ON orders WHEN OLD.inventory_released=0 AND NEW.inventory_released=1 AND OLD.stock_reserved=1 BEGIN UPDATE products SET stock=stock+COALESCE((SELECT SUM(quantity) FROM order_items WHERE order_id=NEW.id AND product_id=products.id),0) WHERE id IN(SELECT product_id FROM order_items WHERE order_id=NEW.id); END;
--> statement-breakpoint
DROP TRIGGER IF EXISTS no_inventory_release_reset;
--> statement-breakpoint
CREATE TRIGGER IF NOT EXISTS no_inventory_release_reset BEFORE UPDATE OF inventory_released ON orders WHEN OLD.inventory_released=1 AND NEW.inventory_released<>1 BEGIN SELECT RAISE(ABORT,'INVENTORY_ALREADY_RELEASED'); END;
--> statement-breakpoint
DROP TRIGGER IF EXISTS settlement_guard;
--> statement-breakpoint
CREATE TRIGGER IF NOT EXISTS settlement_guard BEFORE INSERT ON commission_settlements BEGIN SELECT CASE WHEN NOT EXISTS(SELECT 1 FROM referrals r JOIN orders o ON o.order_no=r.order_no WHERE r.id=NEW.referral_id AND r.status='待结算' AND o.payment_status IN ('已支付','已线下收款') AND o.status NOT IN ('已取消','已关闭','已退款','退款中') AND r.commission=NEW.amount AND NOT EXISTS(SELECT 1 FROM aftersales a WHERE a.order_id=o.id AND a.status IN ('待处理','待寄回','待收货','处理中'))) THEN RAISE(ABORT,'SETTLEMENT_UNAVAILABLE') END; END;
--> statement-breakpoint
DROP TRIGGER IF EXISTS coupon_checkout_guard;
--> statement-breakpoint
CREATE TRIGGER IF NOT EXISTS coupon_checkout_guard BEFORE INSERT ON orders WHEN NEW.promotion_claim_id<>'' BEGIN SELECT CASE WHEN NOT EXISTS(SELECT 1 FROM promotion_claims c JOIN promotions p ON p.id=c.promotion_id WHERE c.id=NEW.promotion_claim_id AND c.owner_phone=NEW.customer_phone AND c.channel=NEW.channel AND c.status='unused' AND p.status='active' AND p.ends_at>NEW.created_at) THEN RAISE(ABORT,'COUPON_UNAVAILABLE') END; END;
--> statement-breakpoint
