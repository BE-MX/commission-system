import {getD1} from '../../db/runtime';
import {paidOrderSql} from './operating-checks';
export async function referralOwner(code:string,buyerPhone:string){
 const sales=await getD1().prepare("SELECT name,phone FROM sales_people WHERE status='active' AND (promo_code=? OR store_code=?) LIMIT 1").bind(code,code).first<{name:string;phone:string}>();
 if(sales)return sales.phone===buyerPhone?null:{name:sales.name,salesPerson:sales.name};
 const candidates=await getD1().prepare("SELECT phone,display_name AS name,sales_person AS salesPerson FROM customer_profiles WHERE UPPER(referral_code)=? AND status='active' LIMIT 2").bind(code).all<{phone:string;name:string;salesPerson:string}>();
 const customer=candidates.results.length===1?candidates.results[0]:null;
 if(!customer||customer.phone===buyerPhone)return null;
 const paid=await getD1().prepare(`SELECT id FROM orders WHERE customer_phone=? AND ${paidOrderSql()} LIMIT 1`).bind(customer.phone).first();
 return paid?{name:customer.name,salesPerson:customer.salesPerson}:null;
}
