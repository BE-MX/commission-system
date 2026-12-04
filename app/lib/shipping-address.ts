export type ShippingAddress={recipient:string;phone:string;address:string};
export function validateShipping(input:unknown):ShippingAddress{
 if(!input||typeof input!=='object')throw new Error('请先填写收货地址');
 const value=input as Record<string,unknown>;
 const recipient=String(value.recipient??'').trim(),phone=String(value.phone??'').trim(),address=String(value.address??'').trim();
 if(!recipient||recipient.length>40)throw new Error('请填写收件人姓名（最多40字）');
 if(!/^1\d{10}$/.test(phone))throw new Error('请填写收件人的11位手机号码');
 if(address.length<8||address.length>240)throw new Error('请填写完整省市区及门牌地址（8至240字）');
 return {recipient,phone,address};
}
export async function addressKey(value:ShippingAddress){return [...new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(JSON.stringify(value))))].map(n=>n.toString(16).padStart(2,'0')).join('');}
