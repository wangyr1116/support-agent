"""Only active in the loopback workbench. Keep the original merchant ticket."""
import os
import re
import requests
from fastapi import HTTPException


def resolve(ticket, previous=None, target=None, *, clear=False):
    url = os.environ["PORTAL_BASE_URL"]
    if not re.fullmatch(r"http://127[.]0[.]0[.]1:[0-9]+",url) or not re.fullmatch(r"T[0-9a-f]{28}",ticket):
        raise HTTPException(403)
    data = None
    if target or clear:
        if not previous or "revision" not in previous:
            raise HTTPException(409,"请重新查询")
        data = dict(order=previous["order_no"],revision=previous["revision"],
                    message=previous["message_id"],target=target,candidates=previous.get("candidates",[]))
    with requests.Session() as session:
        session.trust_env = False
        try:
            r=session.post(url+"/lab/report-link/"+ticket,json=data,timeout=5,
                           headers={"X-Demo-Support":os.environ["DEMO_DIALOG_TOKEN"]},allow_redirects=False)
            if r.status_code==200:
                return r.json()
        except (ValueError, requests.RequestException):
            raise HTTPException(502,"未能核对关联记录") from None
    raise HTTPException(409,"工单或退款记录已变化，请重新查询")
