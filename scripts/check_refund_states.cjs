// Browser rendering fixtures only. No application writes or model calls.
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
async function run(){
  const port=Number(process.argv[2]);
  assert(Number.isInteger(port)&&port>=18746&&port<=18765);
  const browser=await chromium.launch({channel:'msedge',headless:true});
  try{
    const p=await browser.newPage();
    await p.route('**/api/**',r=>r.request().method()==='GET'?r.continue():r.abort());
    await p.goto('http://127.0.0.1:'+port+'/m3');
    await p.waitForSelector('#ticketList button');
    const count=await p.evaluate(()=>{
      let n=0;
      for(const kind of ['user_report','async_refund']){
        for(const status of ['succeeded','failed','unknown','processing','pending']){
          const id='fixture'+kind+status;
          tickets.push({ticket_id:id,ticket_kind:kind});
          const ev={order_no:'PAY-TEST',refund_id:'TESTREFUND',status};
          if(kind==='user_report')ev.revision=1;
          const snapshot={job_rows:[],channel_rows:[],currency:'CNY',amount:3000,reserved:0,settled:0};
          const reply={actions:[],snapshot,state:'diagnosis',evidence:ev};
          const data={tool:'deep',agent_case:true,audit:{result:'insufficient',reason:'语义复核'},
            trace:[],jobs:[],attempts:[],routes:[],errors:[],missing:[],provider:'ark'};
          const s={id,log:[],reply,research:[{data}]};
          currentTicket=id;
          draw(s);
          const check=(ok,label)=>{if(!ok)throw Error(id+' '+label)};
          const terminal=['succeeded','failed'].includes(status);
          check(document.querySelector('.outcome h3').textContent.includes(refundStates[status].title),'headline');
          check(document.querySelector('.finding h3').textContent===refundStates[status].gap,'gap');
          check(!!el('refundReview')===terminal,'optional');
          for(const [state,balanced,stale] of [['investigating',true,false],['investigating',false,false],
            ['investigating',true,true],['pending_user_verification',true,false],['resolved',true,false],['investigating',true,false]]){
            const dialog={status:state,refund_id:stale?'OTHER':ev.refund_id,refund_status:status,binding_revision:ev.revision,balanced};
            s.dialogState=dialog;s.checkedReply=reply;
            reflectRefund(s,dialog);
            const allowed=terminal&&balanced&&!stale&&state==='investigating';
            check(canSubmit(s)===allowed,'submit '+state);
            if(terminal){
              check(el('prepareReply').hidden===!allowed,'draft');
              check(el('refundReview').open===!balanced,'review');
              if(state==='resolved')check(el('refundNext').textContent.includes('已确认解决'),'resolved');
            }
            n++;
          }
        }
      }
      return n;
    });
    assert.equal(count,60);
    console.log(count,'refund state fixtures OK');
  }finally{await browser.close()}
}
run().catch(e=>{console.error(e);process.exitCode=1});
