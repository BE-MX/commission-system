import { getD1 } from "../../db/runtime";
export async function ensureCommerceTables() {
 const db=getD1();
 await db.batch([
  db.prepare(`CREATE TABLE IF NOT EXISTS customer_addresses(id TEXT PRIMARY KEY,owner_phone TEXT NOT NULL,channel TEXT NOT NULL,recipient TEXT NOT NULL,phone TEXT NOT NULL,address TEXT NOT NULL,content_key TEXT NOT NULL,updated_at TEXT NOT NULL,UNIQUE(owner_phone,channel,content_key))`),
  db.prepare(`CREATE TABLE IF NOT EXISTS aftersales(id TEXT PRIMARY KEY,order_id INTEGER NOT NULL,owner_phone TEXT NOT NULL,channel TEXT NOT NULL,kind TEXT NOT NULL,reason TEXT NOT NULL,status TEXT NOT NULL DEFAULT '待处理',reply TEXT NOT NULL DEFAULT '',return_tracking TEXT NOT NULL DEFAULT '',created_at TEXT NOT NULL,updated_at TEXT NOT NULL)`),
  db.prepare(`CREATE TABLE IF NOT EXISTS store_settings(key TEXT PRIMARY KEY,value TEXT NOT NULL)`),
  db.prepare(`CREATE TABLE IF NOT EXISTS material_assets(id TEXT PRIMARY KEY,product_id INTEGER,kind TEXT NOT NULL,title TEXT NOT NULL,url TEXT NOT NULL DEFAULT '',content TEXT NOT NULL DEFAULT '',min_level TEXT NOT NULL DEFAULT 'retail',access TEXT NOT NULL DEFAULT 'members',status TEXT NOT NULL DEFAULT 'active',created_at TEXT NOT NULL)`),
  db.prepare(`CREATE TABLE IF NOT EXISTS promotion_rules(promotion_id INTEGER PRIMARY KEY,min_amount REAL NOT NULL,channel TEXT NOT NULL DEFAULT 'retail')`),
  db.prepare(`CREATE TABLE IF NOT EXISTS promotion_claims(id TEXT PRIMARY KEY,promotion_id INTEGER NOT NULL,owner_phone TEXT NOT NULL,channel TEXT NOT NULL,order_id INTEGER,status TEXT NOT NULL DEFAULT 'unused',created_at TEXT NOT NULL,UNIQUE(promotion_id,owner_phone,channel))`),
  db.prepare(`CREATE UNIQUE INDEX IF NOT EXISTS one_active_aftersale ON aftersales(order_id) WHERE status IN ('待处理','待寄回','待收货','处理中')`),
  db.prepare(`CREATE TABLE IF NOT EXISTS referral_visits(id TEXT PRIMARY KEY,code TEXT NOT NULL,owner_name TEXT NOT NULL,visitor_phone TEXT NOT NULL,channel TEXT NOT NULL,created_at TEXT NOT NULL)`),
  db.prepare(`CREATE TABLE IF NOT EXISTS order_refunds(order_id INTEGER PRIMARY KEY,reference TEXT NOT NULL,amount REAL NOT NULL,created_at TEXT NOT NULL)`),
  db.prepare(`CREATE TABLE IF NOT EXISTS order_receipts(order_id INTEGER PRIMARY KEY,reference TEXT NOT NULL,amount REAL NOT NULL,created_at TEXT NOT NULL)`),
  db.prepare(`CREATE TABLE IF NOT EXISTS commission_settlements(id TEXT PRIMARY KEY,referral_id INTEGER NOT NULL UNIQUE,amount REAL NOT NULL,reference TEXT NOT NULL,created_at TEXT NOT NULL)`),
 ]);
 const salesCols=await db.prepare('PRAGMA table_info(sales_people)').all<{name:string}>();
 if(!salesCols.results.some((c:{name:string})=>c.name==='contact_verified'))await db.prepare('ALTER TABLE sales_people ADD COLUMN contact_verified INTEGER NOT NULL DEFAULT 0').run();
 const cols=await db.prepare('PRAGMA table_info(orders)').all<{name:string}>();
 for(const [name,type] of [['stock_reserved','INTEGER NOT NULL DEFAULT 1'],['has_unpriced','INTEGER NOT NULL DEFAULT 0'],['shipping_json',"TEXT NOT NULL DEFAULT '{}'"],['inventory_released','INTEGER NOT NULL DEFAULT 0'],['subtotal','REAL NOT NULL DEFAULT 0'],['discount','REAL NOT NULL DEFAULT 0'],['promotion_claim_id',"TEXT NOT NULL DEFAULT ''"]]) {
  if(!cols.results.some((c:{name:string})=>c.name===name)) await db.prepare(`ALTER TABLE orders ADD COLUMN ${name} ${type}`).run();
 }
 await db.batch([
 db.prepare('DROP TRIGGER IF EXISTS order_item_stock_guard'),db.prepare('DROP TRIGGER IF EXISTS order_item_stock_deduct'),db.prepare('DROP TRIGGER IF EXISTS restore_cancelled_inventory'),
 db.prepare(`CREATE TRIGGER order_item_stock_guard BEFORE INSERT ON order_items BEGIN SELECT CASE WHEN NEW.quantity<=0 OR NEW.quantity<>CAST(NEW.quantity AS INTEGER) OR NOT EXISTS(SELECT 1 FROM products WHERE id=NEW.product_id AND status='active') OR EXISTS(SELECT 1 FROM orders WHERE id=NEW.order_id AND stock_reserved=1 AND NOT EXISTS(SELECT 1 FROM products WHERE id=NEW.product_id AND stock>=NEW.quantity)) THEN RAISE(ABORT,'INSUFFICIENT_STOCK') END; END`),
 db.prepare(`CREATE TRIGGER order_item_stock_deduct AFTER INSERT ON order_items WHEN (SELECT stock_reserved FROM orders WHERE id=NEW.order_id)=1 BEGIN UPDATE products SET stock=stock-NEW.quantity WHERE id=NEW.product_id; END`),
 db.prepare(`CREATE TRIGGER IF NOT EXISTS confirm_stock_guard BEFORE UPDATE OF stock_reserved ON orders WHEN OLD.stock_reserved=0 AND NEW.stock_reserved=1 BEGIN SELECT CASE WHEN NEW.inventory_released=1 OR EXISTS(SELECT 1 FROM order_items i LEFT JOIN products p ON p.id=i.product_id WHERE i.order_id=NEW.id GROUP BY i.product_id HAVING p.id IS NULL OR p.status<>'active' OR p.stock<SUM(i.quantity)) THEN RAISE(ABORT,'INSUFFICIENT_STOCK') END; END`),
 db.prepare(`CREATE TRIGGER IF NOT EXISTS confirm_stock_deduct AFTER UPDATE OF stock_reserved ON orders WHEN OLD.stock_reserved=0 AND NEW.stock_reserved=1 BEGIN UPDATE products SET stock=stock-(SELECT SUM(quantity) FROM order_items WHERE order_id=NEW.id AND product_id=products.id) WHERE id IN(SELECT product_id FROM order_items WHERE order_id=NEW.id); END`),
 db.prepare(`CREATE TRIGGER restore_cancelled_inventory AFTER UPDATE OF inventory_released ON orders WHEN OLD.inventory_released=0 AND NEW.inventory_released=1 AND OLD.stock_reserved=1 BEGIN UPDATE products SET stock=stock+COALESCE((SELECT SUM(quantity) FROM order_items WHERE order_id=NEW.id AND product_id=products.id),0) WHERE id IN(SELECT product_id FROM order_items WHERE order_id=NEW.id); END`),
 ]);
 await db.prepare(`CREATE TRIGGER IF NOT EXISTS no_inventory_release_reset BEFORE UPDATE OF inventory_released ON orders WHEN OLD.inventory_released=1 AND NEW.inventory_released<>1 BEGIN SELECT RAISE(ABORT,'INVENTORY_ALREADY_RELEASED'); END`).run();
 await db.prepare(`CREATE TRIGGER IF NOT EXISTS settlement_guard BEFORE INSERT ON commission_settlements BEGIN SELECT CASE WHEN NOT EXISTS(SELECT 1 FROM referrals r JOIN orders o ON o.order_no=r.order_no WHERE r.id=NEW.referral_id AND r.status='待结算' AND o.payment_status IN ('已支付','已线下收款') AND o.status NOT IN ('已取消','已关闭','已退款','退款中') AND r.commission=NEW.amount AND NOT EXISTS(SELECT 1 FROM aftersales a WHERE a.order_id=o.id AND a.status IN ('待处理','待寄回','待收货','处理中'))) THEN RAISE(ABORT,'SETTLEMENT_UNAVAILABLE') END; END`).run();
 await db.prepare(`CREATE TRIGGER IF NOT EXISTS coupon_checkout_guard BEFORE INSERT ON orders WHEN NEW.promotion_claim_id<>'' BEGIN SELECT CASE WHEN NOT EXISTS(SELECT 1 FROM promotion_claims c JOIN promotions p ON p.id=c.promotion_id WHERE c.id=NEW.promotion_claim_id AND c.owner_phone=NEW.customer_phone AND c.channel=NEW.channel AND c.status='unused' AND p.status='active' AND p.ends_at>NEW.created_at) THEN RAISE(ABORT,'COUPON_UNAVAILABLE') END; END`).run();
}
