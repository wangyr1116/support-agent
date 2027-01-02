// Run only with a disposable local rules sandbox. Creates and settles synthetic orders.
// node scripts/check_workbench.cjs http://127.0.0.1:PORT 18746
const assert = require('node:assert/strict');
const { chromium } = require('playwright');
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
    assert.equal(list.headers()['x-investigation'], 'rules');
    const tickets = (await list.json()).data;
    const settings = await p.request.get(portal.replace(/\/$/,'')+'/lab/settings');
    assert.equal((await settings.json()).target, 'off');
    const examples = (await (await w.request.get(base+'/api/m3/examples')).json()).data;
    const select = id=>w.locator('#ticketList button').filter({hasText:id}).click();
    const noPlan = async()=>assert.equal(await w.locator('.solutions:visible').count(),0);
    const plan = async()=>{
      await w.waitForSelector('.solutions');
      assert.equal(await w.locator('.solutions:visible').count(),1);
      assert.equal(await w.locator('.outcome [data-sync],.outcome #releaseJob,.finding #releaseJob,.outcome #prepareReply').count(),0);
    };
    async function replay(mode) {
      const panel = w.locator('.solutions .replayBox');
      if(!await panel.evaluate(e=>e.open))await panel.locator('summary').click();
      if(mode)await panel.locator('select').selectOption(mode);
      await panel.locator('#simulate').click();
      await panel.getByText('测试通过',{exact:true}).waitFor({timeout:45000});
    }
    await w.goto(support+'?ticket='+examples[0].ticket_id);
    for(const t of examples){
      await select(t.ticket_id);
      await w.waitForSelector('#checkApi');
      await noPlan();
      await w.click('#checkApi');
      await plan();
      if(t.operations.some(o=>o.executor==='replay'))await replay();
      else {
        await w.click('.solutions button');
        assert(await w.inputValue('#draft'));
      }
      console.log(t.ticket_id,'OK');
    }
    await w.click('[data-group=business]');
    for(const t of tickets.filter(t=>t.ticket_kind==='user_report')){
      await select(t.ticket_id);
      await noPlan();
      await w.getByRole('button',{name:'一键查证'}).click();
      await plan();
      await w.click('.solutions button');
      if(await w.locator('button.pick').count()){
        await w.locator('button.pick').first().click();
        await w.locator('.solutions [data-action=report]').waitFor();
      }
      console.log('report',await w.locator('.solution b').first().innerText());
    }
    await p.goto(portal);
    async function arm(stage,mode){
      const loaded=p.waitForResponse(r=>r.url().endsWith('/lab/settings'));
      await p.click('#openLab');
      await loaded;
      await p.waitForFunction(()=>document.querySelector('#scenario').options.length>0);
      await p.selectOption('#stage',stage);
      if(!['off','blind'].includes(mode))await p.selectOption('#scenario',mode);
      await p.click('#applyPlan');
    }
    async function close(){
      await w.click('[data-send=result]');
      await p.getByText('确认解决',{exact:true}).click();
      await p.locator('#detail').getByText('已解决',{exact:false}).first().waitFor();
    }
    let scheduled;
    const stages={scheduled:'dispatch', pay_timeout:'pay',pay_reject:'pay',queue:'dispatch',
      submit_timeout:'channel',callback:'webhook',delivery_fail:'webhook',off:'off',blind:'blind'};
    for(const [mode,stage] of Object.entries(stages)){
      await p.click('#ordersTab');
      await p.waitForSelector('#shop:not([inert]) #newOrder button');
      await p.click('#newOrder button');
      await p.waitForSelector('[data-action=pay]');
      if(stage==='pay')await arm(stage,mode);
      await p.click('[data-action=pay]');
      if(stage==='pay')await p.click('[data-action=escalate]');
      else{
        await p.waitForSelector('#refundRequest');
        await arm(stage,mode);
        await p.click('#refundRequest button');
        if(mode==='off'){await p.click('#finishProgress');console.log('normal OK');continue}
        await p.click('#sendSupport');
        await p.click('#goSupport');
      }
      await p.waitForURL(/ticket=/);
      await p.waitForSelector('#detail .badge');
      const id=new URL(p.url()).searchParams.get('ticket');
      await w.goto(support+'?ticket='+id);
      if(stage==='pay'){
        await w.waitForSelector('#checkPay');
        await noPlan();
        await w.click('#checkPay');
        await plan();
        if(mode==='pay_timeout'){
          assert(await w.isDisabled('[data-send=result]'));
          await p.click('#ordersTab');
          await p.click('[data-action=check]');
          await p.locator('[data-ticket]').first().click();
          await w.getByText(/最新状态 · 已付款/).waitFor();
          await noPlan();
          await w.click('#checkPay');
        }
        await w.click('#fillPayment');
      }else{
        await w.waitForSelector('#journey');
        await noPlan();
        await w.click('#deep');
        await plan();
        console.log(mode,await w.locator('.finding h3').innerText());
        if(mode==='scheduled'){
          scheduled=id;
          assert(!await w.isVisible('#releaseJob'));
          continue;
        }
        if(mode==='blind')continue;
        if(mode==='submit_timeout'){
          await replay('timeout');
          await replay('query_success');
        }
        if(mode==='callback')await replay();
        await w.click(mode==='queue'?'.solutions #releaseJob':'.solutions [data-sync]');
        await w.click('.solutions #prepareReply');
      }
      await close();
      console.log(mode,'closed');
    }
    await p.goto(portal.replace(/\/$/,'')+'/report?ticket='+scheduled);
    await w.goto(support+'?ticket='+scheduled);
    await w.click('.solutions #prepareReply');
    await close();
    console.log('scheduled closed');
    assert.deepEqual(errors,[]);
  }finally{await browser.close()}
}
main().catch(e=>{console.error(e);process.exitCode=1});
