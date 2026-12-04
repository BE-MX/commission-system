import test from 'node:test';
import assert from 'node:assert/strict';
import {DatabaseSync} from 'node:sqlite';
import {readFileSync} from 'node:fs';
test('new migrations preserve legacy orders and add guarded inquiry confirmation and one-time stock release',()=>{
 const sql=new DatabaseSync(':memory:');const source=readFileSync('db/runtime.ts','utf8');
 for(const table of ['products','orders','order_items','sales_people','referrals','promotions'])sql.exec(source.match(new RegExp('CREATE TABLE IF NOT EXISTS '+table+' \\([\\s\\S]*?\\n    \\)'))[0]);
 sql.exec(readFileSync('drizzle/0010_loving_selene.sql','utf8'));
 sql.exec("INSERT INTO products(id,name,retail_price,price_a,price_b,stock,created_at) VALUES(1,'旧商品',100,90,80,10,'2026-12-01'); INSERT INTO orders(id,order_no,channel,customer_phone,customer_name,created_at) VALUES(1,'OLD','retail','13900000000','旧客户','2026-12-01')");
 sql.exec(readFileSync('drizzle/0012_chemical_blindfold.sql','utf8'));sql.exec(readFileSync('drizzle/0013_wonderful_shard.sql','utf8'));
 assert.equal(sql.prepare("SELECT stock_reserved FROM orders WHERE id=1").get().stock_reserved,1);
 assert.equal(sql.prepare("SELECT customer_name FROM orders WHERE id=1").get().customer_name,'旧客户');
 sql.exec("INSERT INTO orders(id,order_no,channel,customer_phone,customer_name,created_at,stock_reserved,status,payment_status) VALUES(2,'INQUIRY','retail','13900000000','新客户','2026-12-04',0,'待联系','待线下沟通'); INSERT INTO order_items(order_id,product_id,product_name,unit_price,quantity) VALUES(2,1,'旧商品',100,2)");
 assert.equal(sql.prepare('SELECT stock FROM products').get().stock,10);
 sql.exec("UPDATE orders SET stock_reserved=1,status='待发货' WHERE id=2");assert.equal(sql.prepare('SELECT stock FROM products').get().stock,8);
 sql.exec('UPDATE orders SET inventory_released=1 WHERE id=2');sql.exec('UPDATE orders SET inventory_released=1 WHERE id=2');assert.equal(sql.prepare('SELECT stock FROM products').get().stock,10);
 assert.throws(()=>sql.exec('UPDATE orders SET inventory_released=0 WHERE id=2'),/INVENTORY_ALREADY_RELEASED/);
});
