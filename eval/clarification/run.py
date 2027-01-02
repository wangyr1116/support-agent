"""Only frozen synthetic language probes. Default is offline replay."""
import json
import os
import sys
from pathlib import Path
from unittest.mock import patch

root = Path(__file__).resolve().parent
sys.path.insert(0,str(root.parents[1]))
from refund_followup import report_position, candidate_position, explicit_choice
from scripts import ark_planner as ark

rows = [dict(refund_id="M5R"+tail,amount_minor=n) for tail,n in
        [("991abc",3000),("912def",2000),("021abc",3000)]]
cases = [
    ("最新那笔",1),("列表第二项",2),("我说的是最早退的那次",3),
    ("查一下尾号912def",2),("20元那笔没到",2),("两笔30元里后申请的那笔",1),
    ("有一笔30元没到",0),("尾号1abc",0),("我退了两笔，帮忙看看",0),
    ("不是最新那笔，是最早那笔",3),("不是30元，是20元",2),
    ("尾号991abc，金额20元",0),("尾号777777",0),("30块左右，具体记不清",0),
    ("不是第二笔，也不是最早那笔，是第一笔",1),("刚才说错了，再等等我核对",0)
]
prompt = ('同一已确认订单的退款按申请时间从新到旧排列，金额单位为分。'
          '根据最新一句话提议唯一候选，明确纠正时以纠正后的描述为准。'
          '无法唯一确认、线索冲突或无匹配时返回0。仅返回 JSON {"index":整数}，序号从1起。')


def rules(text):
    ids=[r["refund_id"] for r in rows]
    rid=explicit_choice(text,ids)
    old=ids.index(rid)+1 if rid else candidate_position(text,len(ids)) or 0
    return old, old or report_position(text,rows) or 0


def compare():
    path=root/"results.jsonl"
    if sys.argv[1:]==["--live"]:
        path=root/"new.jsonl"
        exchange=ark.exchange
        def record(payload,key,stats):
            body=exchange(payload,key,stats)
            item.update(reply=body["choices"][0]["message"]["content"],
                        usage=body["usage"]["total_tokens"],model=payload["model"])
            return body
        with path.open("x",encoding="utf8") as out,patch.object(ark,"exchange",record):
            for text,_ in cases:
                item=dict(text=text)
                ark.report_json(prompt,dict(refunds=rows,text=text))
                print(json.dumps(item,ensure_ascii=False),file=out,flush=True)
    results=[json.loads(line) for line in path.read_text(encoding="utf8").splitlines()]
    scores=[]
    for i,((text,target),result) in enumerate(zip(cases,results,strict=True),1):
        assert result["text"]==text
        value=json.loads(result["reply"])["index"]
        assert type(value) is int and 0<=value<=3
        old,current=rules(text)
        scores.append((target,old,current,value))
        print(i,text,target,old,current,value)
    for col in (1,2,3):
        print("correct / unique hits / wrong suggestion / missed",
              sum(r[0]==r[col] for r in scores),sum(r[0]==r[col]!=0 for r in scores),
              sum(r[0]!=r[col] and r[col]!=0 for r in scores),sum(r[0]!=0 and r[col]==0 for r in scores))
    print("tokens",sum(r["usage"] for r in results))


if __name__=="__main__":
    compare()
