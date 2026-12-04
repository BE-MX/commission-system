import {ensureDatabase,getD1} from '../../../db/runtime';
import {requireAdminApi} from '../../lib/admin-auth';
import {checkOrigin} from '../../lib/password-login';
import {readStoreSettings,validateSettings} from '../../lib/store-settings';
export async function GET(){await ensureDatabase();return Response.json({settings:await readStoreSettings()},{headers:{'Cache-Control':'no-store'}});}
export async function PUT(request:Request){const denied=await requireAdminApi();if(denied)return denied;if(!checkOrigin(request))return Response.json({error:'请求来源无效'},{status:403});await ensureDatabase();let value;try{value=validateSettings(await request.json());}catch(e){return Response.json({error:(e as Error).message},{status:400});}await getD1().prepare("INSERT INTO store_settings(key,value) VALUES('commerce',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value").bind(JSON.stringify(value)).run();return Response.json({ok:true});}
