"use client";
import {useEffect,useState} from 'react';
import type {ShippingAddress} from '../lib/shipping-address';
export function AddressBook({mode,onChange}:{mode:'retail'|'wholesale';onChange:(a:ShippingAddress|null)=>void}){
 const [saved,setSaved]=useState<(ShippingAddress&{id:string})[]>([]);
 const [draft,setDraft]=useState<ShippingAddress>({recipient:'',phone:'',address:''});
 const [message,setMessage]=useState('');
 const endpoint=`/api/addresses?mode=${mode}`;
 const load=()=>fetch(endpoint).then(r=>r.json()).then(data=>{setSaved(data.addresses??[]);return data.addresses??[];});
 useEffect(()=>{let active=true;fetch(`/api/addresses?mode=${mode}`).then(r=>r.json()).then(data=>{if(!active)return;setSaved(data.addresses??[]);if(data.addresses?.[0]){setDraft(data.addresses[0]);onChange(data.addresses[0]);}}).catch(()=>setMessage('常用地址暂时无法加载，可以直接填写'));return()=>{active=false;};},[mode,onChange]);
 const update=(key:keyof ShippingAddress,value:string)=>{const next={...draft,[key]:value};setDraft(next);onChange(next);};
 return <section className="address-book"><h2>收货地址</h2><p>首次下单请填写，提交订单后自动保存。以后可选用常用地址，也可修改或新增。</p>{saved.length>0&&<div className="saved-addresses">{saved.map(a=><article key={a.id}><button type="button" onClick={()=>{setDraft(a);onChange(a);}}>{a.recipient} · {a.phone}<br/>{a.address}</button><button type="button" onClick={async()=>{const r=await fetch(`${endpoint}&id=${a.id}`,{method:'DELETE'});if(r.ok)await load();else setMessage('删除地址失败');}}>删除地址</button></article>)}</div>}<button type="button" onClick={()=>{const empty={recipient:'',phone:'',address:''};setDraft(empty);onChange(null);}}>填写新地址</button><div className="address-fields"><label>收件人<input autoComplete="shipping name" value={draft.recipient} maxLength={40} onChange={e=>update('recipient',e.target.value)}/></label><label>收件人手机<input autoComplete="shipping tel" inputMode="tel" value={draft.phone} maxLength={11} onChange={e=>update('phone',e.target.value.replace(/\D/g,''))}/></label><label>完整地址<textarea autoComplete="shipping street-address" value={draft.address} maxLength={240} placeholder="省、市、区/县、街道及门牌号" onChange={e=>update('address',e.target.value)}/></label></div>{message&&<p role="status">{message}</p>}</section>;
}
