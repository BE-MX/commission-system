import {getD1} from '../../db/runtime';
import {type StoreCustomer,levelRank} from './store-customer';
import {paidOrderSql} from './operating-checks';
export type Material={id:string;product_id:number|null;kind:string;title:string;url:string;content:string;min_level:string;access:string;status:string};
export async function canReadMaterial(asset:Material,c:StoreCustomer|null){
 if(asset.status!=='active')return false;
 if(asset.product_id){const p=await getD1().prepare('SELECT status,min_level AS level FROM products WHERE id=?').bind(asset.product_id).first<{status:string;level:string}>();if(!p||p.status!=='active'||!c||levelRank[c.level]<levelRank[p.level])return false;}
 if(asset.access==='public')return true;
 if(!c||levelRank[c.level]<levelRank[asset.min_level])return false;
 if(asset.access!=='purchased'||c.mode==='wholesale')return true;
 if(!asset.product_id)return false;
 return Boolean(await getD1().prepare(`SELECT o.id FROM orders o JOIN order_items i ON i.order_id=o.id WHERE o.customer_phone=? AND o.channel=? AND i.product_id=? AND ${paidOrderSql('o')} LIMIT 1`).bind(c.phone,c.mode,asset.product_id).first());
}
export async function catalogMaterials():Promise<Material[]>{
 const rows=await getD1().prepare("SELECT id,name,min_level AS level,images,video_url AS video FROM products WHERE status='active'").all<{id:number;name:string;level:string;images:string;video:string}>();
 const assets:Material[]=[];
 for(const p of rows.results){let images:string[]=[];try{images=JSON.parse(p.images);}catch{images=[];}for(let i=0;i<images.length;i++){if(typeof images[i]==='string')assets.push({id:`catalog-${p.id}-image-${i}`,product_id:p.id,kind:'实拍',title:`${p.name} · 实拍${i+1}`,url:images[i],content:'',min_level:p.level,access:'members',status:'active'});}if(p.video)assets.push({id:`catalog-${p.id}-video-0`,product_id:p.id,kind:'视频',title:`${p.name} · 产品视频`,url:p.video,content:'',min_level:p.level,access:'members',status:'active'});}
 return assets;
}
