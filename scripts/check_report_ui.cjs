// Disposable sandbox only. --live explicitly enables model requests on synthetic data.
// node scripts/check_report_ui.cjs http://127.0.0.1:PORT 18746
const assert = require('node:assert/strict');
const { chromium } = require('playwright');
const live=process.argv.includes('--live');
const portal = process.argv[2];
const port = Number(process.argv[3] || 18746);
assert(/^http:\/\/127\.0\.0\.1:\d+\/?$/.test(portal));
assert(Number.isInteger(port) && port >= 18746 && port <= 18765);
const base = 'http://127.0.0.1:' + port;
const support = base + '/m3';

async function main() {
  const browser = await chromium.launch({channel:'msedge', headless:true});
  try {
    const p = await browser.newPage();
    const w = await browser.newPage();
    const errors = [];
    for (const page of [p,w]) {
      page.setDefaultTimeout(15000);
      page.on('pageerror', e=>errors.push(e.message));
      page.on('dialog', d=>d.accept());
    }
    const list = await w.request.get(base+'/api/m3/tickets');
    assert.equal(list.headers()['x-investigation'], live?'agent':'rules');

    const post=async(route,data)=>{
      const res=await p.request.post(new URL(route,portal).href,{data,headers:{Origin:new URL(portal).origin}});
      assert(res.ok(),route);
      return res.json();
    };
    const key=()=>require('node:crypto').randomUUID();
    const order=(await post('/lab/checkout',{amount:10000,request:key(),integrated:true})).order_no;
    await post('/lab/checkout/'+order,{action:'pay'});
    for(const target of ['off','submit_timeout']){
      await post('/lab/settings',{target});
      const rid=(await post('/lab/orders/'+order+'/refund',{amount:3000,request:key()})).refund_id;
      await p.goto(portal);
      await p.waitForFunction(async id=>{
        const r=await (await fetch('/lab/refunds/'+id+'/progress')).json();
        return r.attention||r.status==='succeeded';
      },rid);
    }
    await p.click('#ticketsTab');
    if(!await p.locator('#description').isVisible())await p.click('#reportForm summary');
    await p.fill('#description','我退了两笔30元，最近那笔还没收到。');
    const created=p.waitForResponse(r=>r.request().method()==='POST'&&r.url().endsWith('/api/tickets'));
    await p.click('#reportForm button');
    const id=(await (await created).json()).data.ticket_id;
    await w.goto(support+'?ticket='+id);
    const btn=name=>w.getByRole('button',{name,exact:true});
    await btn('一键查证').click();
    await w.locator('#dialog').getByText(/缺少有效订单号/).waitFor();
    await p.fill('[aria-label="补充订单号"]',order);
    await p.fill('[aria-label="补充说明"]','想核实最近那笔。');
    await p.click('#merchantChat button[type=submit],#merchantChat form button');
    await w.getByText(/商家已补充信息/).waitFor();
    await btn('重新查询').click();
    await w.locator('button.pick').last().click();
    await btn('确认，查询这笔').click();
    await btn('改选退款').click();
    await w.fill('[aria-label=回复]','30元');
    await w.locator('[aria-label=回复]').press('Enter');
    await w.getByText(/还不能唯一定位/).waitFor();
    if(live){
      const proposal=w.waitForResponse(r=>r.url().endsWith('/followup'),{timeout:35000});
      await w.fill('[aria-label=回复]','两笔30元里后申请的那笔');
      await w.locator('[aria-label=回复]').press('Enter');
      const reply=(await (await proposal).json()).data;
      console.log('candidate',reply.state,reply.suggestion_source,reply.position);
      assert.equal(reply.suggestion_source,'model');
      assert.equal(reply.position,1);
      await w.getByText(/Agent 推荐第 1 笔/).waitFor();
      await btn('不是这笔，重新选择').click();
    }
    await w.fill('[aria-label=回复]','最新那笔');
    await w.locator('[aria-label=回复]').press('Enter');
    await btn('确认，查询这笔').click();
    await w.waitForSelector('#journey');
    const inspections=[];
    w.on('request',r=>{if(r.url().endsWith('/inspect'))inspections.push(r.postDataJSON())});
    const inspection=w.waitForResponse(r=>r.url().endsWith('/inspect'),{timeout:100000});
    await w.click('#deep');
    const report=(await (await inspection).json()).data;
    if(live){
      console.log('conditional audit',report.conditional_audit, report.audit?.reason,report.audit?.result);
      console.log(report.trace,report.errors, report.audit?.analysis, report.peers?.length);
      assert(report.agent_case && report.conditional_audit && report.audit);
      assert(report.peers?.length===1);
      assert(report.audit.analysis?.advice && report.audit.analysis.gap);
      assert.equal(report.audit.result,'passed');
      assert.equal(report.audit.items[0].record,'E1');
      assert(report.audit.items.some(row=>row.record?.startsWith('E2.') && row.text.includes('504')));
      assert(report.trace.length<=4 && new Set(report.trace).size===report.trace.length);
    }
    await w.waitForSelector('.finding',{timeout:live?100000:15000});
    if(live)assert((await w.locator('.finding').innerText()).includes('Agent 分析'));
    const initial=await w.locator('.finding h3').innerText();
    await w.click('.finding details:first-of-type summary');
    await p.fill('[aria-label="补充说明"]','这笔还需要等待多久？');
    await p.click('#merchantChat form button');
    await w.locator('#supportChat article').getByText(/这笔还需要等待多久/).waitFor();
    await w.fill('#supportChat textarea','正在核实渠道记录，请稍等。');
    await w.click('[data-send=reply]');
    await p.locator('#merchantChat article').getByText(/正在核实渠道记录/).waitFor();
    await w.locator('#ticketList button').filter({hasText:id}).click();
    await w.getByText('补充调查',{exact:true}).click();
    await w.fill('#challenge','其他退款有影响吗？');
    const follow=live?w.waitForResponse(r=>r.url().endsWith('/inspect') && r.request().postDataJSON()?.review_id,{timeout:75000}):null;
    await w.locator('#challenge').press('Enter');
    if(follow){
      const update=(await (await follow).json()).data;
      console.log('follow-up',update.tool,update.audit?.result);
      assert.equal(update.tool,'scope');
      assert.equal(update.audit?.result,'passed');
    }
    await w.locator('.checks').getByText('其他退款有影响吗？',{exact:true}).waitFor({timeout:75000});
    assert(await w.locator('.finding details:first-of-type').evaluate(el=>el.open));
    await w.locator('#ticketList button').filter({hasNotText:id}).first().click();
    await w.locator('#ticketList button').filter({hasText:id}).click();
    assert.equal(await w.locator('.finding h3').innerText(),initial);
    assert.equal(inspections.filter(r=>r.deep).length,1);
    if(live){
      const review=inspections.filter(r=>r.review_id);
      assert.equal(review.length,1);
      assert.equal(review[0].turn,inspections.find(r=>r.deep).turn);
      console.log('single targeted follow-up used same investigation turn');
    }
    console.log('reply + merchant follow-up + targeted read + reopen: 1 deep inspection');
    await w.click('.solutions [data-sync]');
    await w.waitForSelector('#prepareReply:visible');
    const extra=w.locator('#arrivalReview');
    assert.equal(await extra.evaluate(el=>el.open),false);
    assert.equal(await w.locator('#deep').isVisible(),false);
    assert.match(await w.locator('#successNext').innerText(),/回复商家/);
    assert.equal(inspections.filter(r=>r.deep).length,1);
    if(!live){
      // Simulate an inconclusive optional analysis, without calling a provider.
      await w.route('**/inspect',async route=>{
        if(!route.request().postDataJSON()?.deep)return route.continue();
        const response=await route.fetch(), payload=await response.json();
        Object.assign(payload.data,{agent_case:true,audit:{result:'insufficient',reason:'语义复核'}});
        await route.fulfill({response,json:payload});
      });
      await extra.locator('summary').first().click();
      await w.click('#deep');
      await w.getByText('暂无额外的到账信息').waitFor();
      assert.equal(await w.getByText('请人工核对原始记录').count(),0);
      assert(await w.locator('#prepareReply').isVisible());
      await extra.locator('summary').first().click();
      await w.route('**/dialog',async route=>{
        const response=await route.fetch(),payload=await response.json();
        payload.balanced=false;
        await route.fulfill({response,json:payload});
      });
      await w.locator('#successNext[data-phase=unbalanced]').waitFor({timeout:6000});
      assert(await w.locator('#prepareReply').isHidden());
      assert(await w.locator('[data-send=result]').isDisabled());
      assert(await w.locator('#deep').isVisible());
      await w.unroute('**/dialog');
      await w.waitForSelector('#prepareReply:visible');
      console.log('success, optional review failure, amount mismatch and recovery OK');
    }
    await w.click('.solutions #prepareReply');
    await w.click('[data-send=result]');
    await p.getByText('确认解决',{exact:true}).click();
    await p.locator('#detail').getByText('已解决',{exact:false}).first().waitFor();
    assert.deepEqual(errors,[]);
    console.log('UI: supplement, correction, ambiguity, sync and merchant confirmation OK');
  } finally {await browser.close()}
}
main().catch(e=>{console.error(e);process.exitCode=1});
