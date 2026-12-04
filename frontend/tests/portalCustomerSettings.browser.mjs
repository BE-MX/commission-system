import { withPortalConfiguration } from './portalCustomerFixture.mjs'
import { createRequire } from 'node:module'
import assert from 'node:assert/strict'
import { mkdir } from 'node:fs/promises'
const { chromium } = createRequire(import.meta.url)(process.env.PORTAL_PLAYWRIGHT_MODULE || 'playwright')
const origin = process.env.PORTAL_ADMIN_ORIGIN || 'http://127.0.0.1:3026'
assert.match(origin, /^http:\/\/127\.0\.0\.1:\d+$/)
const output = process.env.PORTAL_QA_OUTPUT || '../tmp/portal-customer-settings/admin'
await mkdir(output, { recursive: true })
const id = n => `${String(n).padStart(8, '0')}-1111-4111-8111-111111111111`
const customers = [1,2].map(n => withPortalConfiguration({ id:id(n), company_display_name:`Synthetic ${n}`, canonical_customer_id:String(n), sales_user_id:'5', row_version:3, status:'enabled', capabilities:{can_view_price:true, can_order:true}, catalog_version:7, mapping_version:1, catalog_item_ids:[id(3),id(4)], accounts:{items:[],total:0} }))
for (const [width,colorScheme] of [[1440,'light'],[390,'light'],[1440,'dark'],[390,'dark']]) {
  const browser = await chromium.launch({headless:true,executablePath:process.env.PORTAL_CHROMIUM})
  const context = await browser.newContext({viewport:{width,height:1000},colorScheme})
  const page = await context.newPage(), errors = [], writes = [], reads = []
  let lose = false, delay = false, delayed, release, largeCatalog = false, modelCatalog = false
  const gate = new Promise(resolve => { release=resolve })
  const delivery = n => ({contact_name:`Buyer ${n}`,phone:'123456',address_line1:`Existing address ${n}`,address_line2:'',city:'Paris',region:'',postal_code:'',country_code:'FR'})
  const saved = {1:delivery(1),2:delivery(2)}, versions = {1:5,2:7}
  await context.addInitScript(() => {localStorage.setItem('ark_access_token','synthetic-test-only');sessionStorage.setItem('leshine_welcome_shown_session','1')})
  page.on('pageerror',e=>errors.push(e.message))
  await context.route('**/api/**',async route=>{
    const req=route.request(),path=new URL(req.url()).pathname
    if(!path.startsWith('/api/'))return route.continue()
    const send=(data,status=200)=>route.fulfill({status,json:{code:status,message:'ok',data}})
    if(path==='/api/auth/me')return route.fulfill({json:{id:5,name:'Synthetic Sales',roles:[],permissions:['portal_access:read','portal_access:admin']}})
    if(path==='/api/auth/refresh')return route.fulfill({json:{access_token:'synthetic-test-only'}})
    if(path==='/api/portal/admin/v1/customers')return send({items:customers,total:2})
    const match=path.match(/\/customers\/([^/]+)(?:\/(delivery|prices))?$/)
    if(match){
      const n=customers.findIndex(c=>c.id===match[1])+1,section=match[2]
      if(!section)return send(customers[n-1])
      if(req.method()==='PUT'){
        writes.push({n,section,body:req.postDataJSON(),version:req.headers()['if-match']})
        if(section==='delivery'){assert.equal(req.headers()['if-match'],`"${versions[n]}"`);saved[n]=req.postDataJSON().delivery;versions[n]++}
        if(lose){lose=false;return route.abort('failed')}
        return send({row_version:versions[n]})
      }
      reads.push({n,section})
      if(delay&&n===1&&section==='delivery'){delay=false;delayed=true;await gate;try{return await send({delivery:delivery(1),row_version:5})}catch{return}}
      if(section==='delivery')return send({delivery:saved[n],row_version:versions[n]})
      if(modelCatalog){const row=(n,model,color,weight)=>({id:id(n),model_name:model,color_name:color,length:'14',weight,sale_unit:'piece',grade:'B3',color_type:'单色',standard_price:'9.0000',unit_price:null});return send({row_version:3,facets:{models:['Mini Clip In','Mini I Tip','Mini Tape In'],grades:['B3'],color_types:['单色']},items:[row(30,'Mini Tape In','#1','20g'),row(31,'Mini I Tip','#1','20g'),row(32,'Mini Clip In','#1','20g'),row(33,'Mini I Tip','#1','50g')]})}
      if(largeCatalog)return send({row_version:3,facets:{grades:[],color_types:[]},items:Array.from({length:189},(_,index)=>({id:id(index+10),model_name:'Bulk product',color_name:`#${index+1}`,length:'16',weight:'20g',sale_unit:'piece',standard_price:'17.2200',unit_price:null}))})
      return send({row_version:3,facets:{grades:['B1','B3'],color_types:['单色','P色']},items:[{id:id(3),model_name:'Standard Double Drawn Genius Weft',color_name:'#1',length:'16',weight:'20g',sale_unit:'piece',grade:'B3',color_type:'单色',standard_price:'17.2200',unit_price:null},{id:id(4),model_name:'Standard Double Drawn Genius Weft',color_name:'#4',length:'16',weight:'20g',sale_unit:'piece',grade:'B3',color_type:'单色',standard_price:'17.2200',unit_price:'15.5000'},{id:id(5),model_name:'Standard Double Drawn Genius Weft',color_name:'#P6/8',length:'18',weight:'20g',sale_unit:'piece',grade:'B1',color_type:'P色',standard_price:'17.2200',unit_price:null}]})
    }
    return send({})
  })
  const dialog=()=>page.locator('.portal-customer-settings:visible')
  const manage=async n=>{await page.locator(`button[data-portal-access="${id(n)}"]`).click();await page.getByRole('button',{name:'客户地址',exact:true}).waitFor()}
  const open=async section=>{await page.getByRole('button',{name:section==='delivery'?'客户地址':'商品价格',exact:true}).click();await dialog().waitFor()}
  const close=async()=>{await dialog().getByRole('button',{name:'关闭',exact:true}).click();await dialog().waitFor({state:'hidden'})}
  try{
    await page.goto(origin+'/portal/customers');await manage(1);await open('delivery')
    assert.equal(new URL(page.url()).pathname,'/portal/customers')
    assert.equal(await page.title(),'客户访问与账号 - 莱莎方舟')
    await dialog().getByLabel('联系人',{exact:true}).waitFor()
    assert.equal(await dialog().getByLabel('地址',{exact:true}).inputValue(),'Existing address 1')
    await dialog().getByLabel('地址',{exact:true}).fill('Updated customer address')
    await dialog().getByRole('button',{name:'保存',exact:true}).click();await dialog().waitFor({state:'hidden'})
    assert.equal(writes[0].version,'"5"');assert.equal(writes[0].body.delivery.address_line1,'Updated customer address')
    await open('prices');await dialog().getByLabel('Standard Double Drawn Genius Weft #1 16 20g piece 客户单价',{exact:true}).waitFor()
    assert.equal(await dialog().getByLabel('Standard Double Drawn Genius Weft #1 16 20g piece 客户单价',{exact:true}).inputValue(),'17.2200')
    assert.equal(await dialog().getByLabel('Standard Double Drawn Genius Weft #4 16 20g piece 客户单价',{exact:true}).inputValue(),'15.5000')
    const priceRows=()=>dialog().locator('.el-table__body tr')
    await dialog().getByLabel('长度',{exact:true}).fill('18');assert.equal(await priceRows().count(),1)
    await dialog().getByLabel('长度',{exact:true}).fill('1');assert.equal(await priceRows().count(),0)
    await dialog().getByLabel('长度',{exact:true}).fill('');await dialog().getByLabel('克重',{exact:true}).fill('20');assert.equal(await priceRows().count(),3)
    await dialog().getByLabel('克重',{exact:true}).fill('')
    for(const [label,option] of [['等级','B1'],['颜色类型','P色']]){
      await dialog().locator('.price-filters .el-select:not(.model-filter)').nth(label==='等级'?0:1).click();await page.getByRole('option',{name:option,exact:true}).click()
      await dialog().getByLabel('Standard Double Drawn Genius Weft #P6/8 18 20g piece 客户单价',{exact:true}).waitFor();assert.equal(await priceRows().count(),1)
      await dialog().locator('.price-filters .el-select:not(.model-filter)').nth(label==='等级'?0:1).hover();await dialog().locator('.price-filters .el-select:not(.model-filter)').nth(label==='等级'?0:1).locator('.el-select__clear').click();assert.equal(await priceRows().count(),3)
    }
    const heights=await dialog().locator('.price-filters > *').evaluateAll(els=>els.map(el=>Math.round(el.getBoundingClientRect().height)));assert.equal(new Set(heights).size,1,String(heights))
    await dialog().getByLabel('选择 Standard Double Drawn Genius Weft #1 16 20g piece',{exact:true}).check()
    assert.equal(await dialog().getByText(/^已选 1 项/).count(),0)
    await dialog().getByLabel('颜色',{exact:true}).fill('#4')
    await dialog().getByLabel('选择当前筛选结果',{exact:true}).check()
    await dialog().getByText('已选 2 项，其中当前结果可见 1 项；批量单价只应用到可见的 1 项。',{exact:true}).waitFor()
    await dialog().getByLabel('批量单价',{exact:true}).fill('19.25')
    await dialog().getByRole('button',{name:'应用到所选 1 项',exact:true}).click()
    assert.equal(await dialog().getByLabel('Standard Double Drawn Genius Weft #4 16 20g piece 客户单价',{exact:true}).inputValue(),'19.25')
    await dialog().getByLabel('颜色',{exact:true}).fill('')
    assert.equal(await dialog().getByText(/^已选 2 项/).count(),0)
    assert.equal(await dialog().getByLabel('Standard Double Drawn Genius Weft #1 16 20g piece 客户单价',{exact:true}).inputValue(),'17.2200')
    assert.equal(await dialog().getByLabel('Standard Double Drawn Genius Weft #P6/8 18 20g piece 客户单价',{exact:true}).inputValue(),'17.2200')
    assert.ok(await dialog().getByLabel('选择 Standard Double Drawn Genius Weft #1 16 20g piece',{exact:true}).isChecked())
    assert.ok(await dialog().evaluate(el=>el.getBoundingClientRect().left>=0&&el.getBoundingClientRect().right<=innerWidth+1))
    await page.screenshot({path:`${output}/prices-${width}-${colorScheme}.png`,fullPage:true})
    await dialog().getByRole('button',{name:'保存',exact:true}).click();await dialog().waitFor({state:'hidden'})
    assert.equal(writes[1].version,'"3"');assert.deepEqual(writes[1].body,{items:[{item_id:id(4),unit_price:'19.2500'}]})
    await open('prices')
    const price = (color, length='16') => dialog().getByLabel(`Standard Double Drawn Genius Weft ${color} ${length} 20g piece 客户单价`,{exact:true})
    await price('#1').fill('0')
    await dialog().getByLabel('颜色',{exact:true}).fill('#4')
    const beforeInvalid = writes.length
    await dialog().getByRole('button',{name:'保存',exact:true}).click()
    const zeroError = dialog().getByRole('alert')
    await zeroError.waitFor()
    const zeroMessage = await zeroError.innerText()
    for (const part of ['Standard Double Drawn Genius Weft','#1','16','20g','0']) assert.ok(zeroMessage.includes(part),zeroMessage)
    assert.equal(await dialog().getByLabel('颜色',{exact:true}).inputValue(),'')
    assert.equal(await price('#1').evaluate(el=>document.activeElement===el),true)
    assert.equal(writes.length,beforeInvalid)
    await price('#1').fill('   ')
    await dialog().getByRole('button',{name:'保存',exact:true}).click()
    assert.ok((await dialog().getByRole('alert').innerText()).includes('#1'))
    assert.equal(writes.length,beforeInvalid)
    await dialog().getByLabel('颜色',{exact:true}).fill('')
    await price('#1').fill('48.29')
    await price('#P6/8','18').fill('48.12345')
    await dialog().getByLabel('颜色',{exact:true}).fill('#4')
    await dialog().getByRole('button',{name:'保存',exact:true}).click()
    const precisionMessage = await dialog().getByRole('alert').innerText()
    for (const part of ['Standard Double Drawn Genius Weft','#P6/8','18','20g','48.12345']) assert.ok(precisionMessage.includes(part),precisionMessage)
    assert.equal(await dialog().getByLabel('颜色',{exact:true}).inputValue(),'')
    assert.equal(await price('#P6/8','18').evaluate(el=>document.activeElement===el),true)
    assert.equal(writes.length,beforeInvalid)
    await dialog().getByLabel('颜色',{exact:true}).fill('')
    await price('#4').fill('　４８．２９　')
    await price('#P6/8','18').fill('')
    await dialog().getByRole('button',{name:'保存',exact:true}).click();await dialog().waitFor({state:'hidden'})
    assert.equal(writes.at(-1).version,'"3"')
    assert.deepEqual(writes.at(-1).body,{items:[{item_id:id(3),unit_price:'48.2900'},{item_id:id(4),unit_price:'48.2900'},{item_id:id(5),unit_price:null}]})
    modelCatalog=true;await open('prices');await dialog().getByLabel('Mini Tape In #1 14 20g piece 客户单价',{exact:true}).waitFor()
    const modelSelect=dialog().locator('.price-filters .model-filter'),modelRows=()=>dialog().locator('.el-table__body tr')
    assert.equal(await modelRows().count(),4)
    await modelSelect.click();await page.keyboard.type('i tip');await page.waitForTimeout(300);await page.screenshot({path:`${output}/prices-model-search-${width}-${colorScheme}.png`})
    assert.deepEqual(await page.locator('.portal-model-filter-popper .el-select-dropdown__item:visible').allInnerTexts(),['Mini I Tip'])
    await page.getByRole('option',{name:'Mini I Tip',exact:true}).click();assert.equal(await modelRows().count(),2)
    await page.keyboard.press('Control+A');await page.keyboard.type('clip');await page.getByRole('option',{name:'Mini Clip In',exact:true}).click()
    await page.keyboard.press('Escape');assert.equal(await modelRows().count(),3)
    await dialog().getByLabel('克重',{exact:true}).fill('20');assert.equal(await modelRows().count(),2)
    assert.equal(await dialog().getByLabel('Mini Tape In #1 14 20g piece 客户单价',{exact:true}).count(),0)
    const filterHeights=await dialog().locator('.price-filters > *').evaluateAll(els=>els.map(el=>Math.round(el.getBoundingClientRect().height)));assert.equal(new Set(filterHeights).size,1,String(filterHeights))
    await dialog().getByLabel('选择当前筛选结果',{exact:true}).check();await dialog().getByRole('button',{name:'应用到所选 2 项',exact:true}).waitFor()
    await page.waitForTimeout(300);await page.screenshot({path:`${output}/prices-models-${width}-${colorScheme}.png`,fullPage:true})
    await modelSelect.hover();await modelSelect.locator('.el-select__clear').click();assert.equal(await modelRows().count(),3)
    await dialog().getByLabel('克重',{exact:true}).fill('');assert.equal(await modelRows().count(),4)
    await close();await open('prices');await dialog().getByLabel('Mini Tape In #1 14 20g piece 客户单价',{exact:true}).waitFor()
    const pick=async name=>{await modelSelect.click();await page.keyboard.press('Control+A');await page.keyboard.type(name);await page.getByRole('option',{name,exact:true}).click();await dialog().locator('.el-dialog__title').click();await page.locator('.el-popper.portal-model-filter-popper').waitFor({state:'hidden'})}
    const clearModels=async()=>{await modelSelect.hover();await modelSelect.locator('.el-select__clear').click()}
    const modelPrice=(model,weight='20g')=>dialog().getByLabel(`${model} #1 14 ${weight} piece 客户单价`,{exact:true})
    await pick('Mini I Tip');assert.equal(await modelRows().count(),2)
    await dialog().getByLabel('选择当前筛选结果',{exact:true}).check();await dialog().getByRole('button',{name:'应用到所选 2 项',exact:true}).waitFor()
    await clearModels();await pick('Mini Clip In');assert.equal(await modelRows().count(),1)
    assert.ok(await dialog().getByRole('button',{name:'应用到所选 0 项',exact:true}).isDisabled())
    await dialog().getByText('已选 2 项，其中当前结果可见 0 项；批量单价只应用到可见的 0 项。',{exact:true}).waitFor()
    await dialog().getByLabel('选择当前筛选结果',{exact:true}).check()
    await dialog().getByText('已选 3 项，其中当前结果可见 1 项；批量单价只应用到可见的 1 项。',{exact:true}).waitFor()
    await dialog().getByLabel('批量单价',{exact:true}).fill('7.5');await dialog().getByRole('button',{name:'应用到所选 1 项',exact:true}).click()
    assert.equal(await modelPrice('Mini Clip In').inputValue(),'7.5')
    await clearModels();assert.equal(await modelRows().count(),4)
    assert.equal(await modelPrice('Mini I Tip').inputValue(),'9.0000');assert.equal(await modelPrice('Mini I Tip','50g').inputValue(),'9.0000')
    assert.ok(await dialog().getByLabel('选择 Mini I Tip #1 14 50g piece',{exact:true}).isChecked())
    await dialog().getByRole('button',{name:'应用到所选 3 项',exact:true}).waitFor()
    await dialog().getByRole('button',{name:'保存',exact:true}).click();await dialog().waitFor({state:'hidden'})
    assert.deepEqual(writes.at(-1).body,{items:[{item_id:id(32),unit_price:'7.5000'}]})
    modelCatalog=false
    largeCatalog=true;await open('prices')
    await dialog().getByLabel('选择当前筛选结果',{exact:true}).check()
    await dialog().getByLabel('批量单价',{exact:true}).fill('48.29')
    await dialog().getByRole('button',{name:'应用到所选 189 项',exact:true}).click()
    await dialog().getByRole('button',{name:'保存',exact:true}).click();await dialog().waitFor({state:'hidden'})
    assert.deepEqual(writes.at(-1).body,{items:Array.from({length:189},(_,index)=>({item_id:id(index+10),unit_price:'48.2900'}))})
    largeCatalog=false
    await open('delivery');await dialog().getByLabel('地址',{exact:true}).fill('Committed despite response loss');lose=true
    await dialog().getByRole('button',{name:'保存',exact:true}).click();await dialog().getByText('保存结果未确认，请读取当前资料核对后再编辑。',{exact:true}).waitFor()
    assert.equal(await dialog().getByRole('button',{name:'保存',exact:true}).isDisabled(),true)
    assert.equal(await dialog().getByLabel('地址',{exact:true}).isDisabled(),true)
    const count=writes.length, readCount=reads.length
    await dialog().getByRole('button',{name:'读取当前资料',exact:true}).click()
    await dialog().getByLabel('地址',{exact:true}).waitFor()
    assert.equal(await dialog().getByLabel('地址',{exact:true}).inputValue(),'Committed despite response loss')
    assert.equal(writes.length,count);assert.equal(reads.length,readCount+1)
    await page.screenshot({path:`${output}/delivery-${width}-${colorScheme}.png`,fullPage:true})
    await close();delay=true;await open('delivery')
    await page.waitForFunction(()=>Boolean(document.querySelector('.portal-customer-settings .el-loading-mask')))
    assert.equal(delayed,true)
    await page.goto(origin+'/portal/customers');await manage(2);await open('delivery');await dialog().getByLabel('联系人',{exact:true}).waitFor()
    assert.equal(await dialog().getByLabel('地址',{exact:true}).inputValue(),'Existing address 2')
    release();await page.waitForTimeout(150)
    assert.equal(await dialog().getByLabel('地址',{exact:true}).inputValue(),'Existing address 2')
    assert.deepEqual(errors,[])
    console.log(JSON.stringify({width,colorScheme,status:'pass',simulatedWrites:writes.length,checks:['existing address','model keyword multi-select filter','batch price only visible selection','version header','price validation and focus','189 item batch','empty price reset','uncertain GET only','cross customer late response']}))
  }catch(e){await page.screenshot({path:`${output}/failure-${width}-${colorScheme}.png`,fullPage:true});console.log((await page.locator('body').innerText()).slice(-3000));throw e}finally{release();await browser.close()}
}
