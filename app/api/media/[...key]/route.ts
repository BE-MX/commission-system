import {ensureDatabase,getD1} from "../../../../db/runtime";
import {requireAdminApi} from "../../../lib/admin-auth";
import {storeCustomer} from "../../../lib/store-customer";
import {canReadMaterial,type Material} from "../../../lib/material-access";
import {readStoreSettings} from "../../../lib/store-settings";
import { env } from "cloudflare:workers";

export const dynamic = "force-dynamic";

export async function GET(request: Request, context: { params: Promise<{ key: string[] }> }) {
  const { key } = await context.params;
  await ensureDatabase();
  const path='/api/media/'+key.join('/');
  if(await requireAdminApi()){
    const settings=await readStoreSettings();
    let allowed=settings.qrUrl===path;
    let c=await storeCustomer(request);
    if(!c){const u=new URL(request.url);u.searchParams.set('mode','wholesale');c=await storeCustomer(new Request(u,{headers:request.headers}));}
    const assets=await getD1().prepare("SELECT * FROM material_assets WHERE url=? AND status='active'").bind(path).all<Material>();
    for(const asset of assets.results){if(await canReadMaterial(asset,c))allowed=true;}
    if(c){
      const rows=await getD1().prepare("SELECT min_level AS level,images,video_url AS video FROM products WHERE status='active'").all<{level:string;images:string;video:string}>();
      const ranks:Record<string,number>={retail:0,a:1,b:2};
      if(rows.results.some((p:{level:string;images:string;video:string})=>ranks[c.level]>=ranks[p.level]&&(p.video===path||(()=>{try{return JSON.parse(p.images).includes(path);}catch{return false;}})())))allowed=true;
    }
    if(!allowed)return new Response('素材不存在或无权限',{status:404});
  }
  const storage = env as unknown as { MEDIA?: R2Bucket; MEDIA_KV?: KVNamespace };
  if (storage.MEDIA) {
    const object = await storage.MEDIA.get(key.join("/"));
    if (!object) return new Response("素材不存在", { status: 404 });
    const headers = new Headers();
    object.writeHttpMetadata(headers);
    headers.set("etag", object.httpEtag);
    headers.set("cache-control", "private, no-store");
    return new Response(object.body, { headers });
  }
  if (storage.MEDIA_KV) {
    const object = await storage.MEDIA_KV.getWithMetadata<{ contentType?: string }>(key.join("/"), { type: "stream" });
    if (!object.value) return new Response("素材不存在", { status: 404 });
    return new Response(object.value, { headers: { "content-type": object.metadata?.contentType ?? "application/octet-stream", "cache-control": "private, no-store" } });
  }
  return new Response("素材存储尚未连接", { status: 503 });
}
