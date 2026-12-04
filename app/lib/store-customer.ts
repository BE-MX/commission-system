import { getRetailPhone } from './retail-session';
import { getWholesaleAccount } from './wholesale-session';
export type StoreCustomer={phone:string;mode:'retail'|'wholesale';level:'retail'|'a'|'b'};
export async function storeCustomer(request:Request):Promise<StoreCustomer|null>{
 const mode=new URL(request.url).searchParams.get('mode')==='wholesale'?'wholesale':'retail';
 if(mode==='wholesale'){const a=await getWholesaleAccount(request.headers.get('cookie'));return a?{phone:a.phone,mode,level:a.level}:null;}
 const phone=await getRetailPhone(request.headers.get('cookie'));return phone?{phone,mode,level:'retail'}:null;
}
export const levelRank:Record<string,number>={retail:0,a:1,b:2};
