import {getD1} from '../../db/runtime';
import {defaultSettings,type StoreSettings} from "./store-settings-shared";
export {defaultSettings,type StoreSettings} from "./store-settings-shared";
export async function readStoreSettings():Promise<StoreSettings>{
 const row=await getD1().prepare("SELECT value FROM store_settings WHERE key='commerce'").first<{value:string}>();
 try{return {...defaultSettings,...JSON.parse(row?.value??'{}')};}catch{return defaultSettings;}
}
export function validateSettings(body:Record<string,unknown>):StoreSettings{
 const value={...defaultSettings,...body};
 for(const key of ['phone','wechat','enterpriseUrl','qrUrl','aftersalePolicy'] as const){if(typeof value[key]!=='string'||value[key].length>(key==='aftersalePolicy'?4000:500))throw new Error('客服资料或售后说明格式无效');}
 if(value.phone&&!/^[+\d\s-]{5,24}$/.test(value.phone))throw new Error('联系电话格式无效');
 if(value.enterpriseUrl&&!/^https:\/\/(work\.weixin\.qq\.com|qy\.weixin\.qq\.com|u\.wechat\.com)\//.test(value.enterpriseUrl))throw new Error('请填写官方企业微信HTTPS客服链接');
 if(value.qrUrl&&!/^\/api\/media\/[\w/.-]+$/.test(value.qrUrl))throw new Error('请使用后台上传的客服二维码');
 if(typeof value.commissionEnabled!=='boolean'||typeof value.promotionsEnabled!=='boolean'||!Number.isFinite(value.commissionRate)||value.commissionRate<0||value.commissionRate>100)throw new Error('佣金比例须为0至100');
 return Object.fromEntries(Object.keys(defaultSettings).map(key=>[key,value[key as keyof StoreSettings]])) as StoreSettings;
}
