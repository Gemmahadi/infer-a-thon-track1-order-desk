"""Demo UI for Track 1 (FastAPI, single file, no build step).

Run from track1/ with the SIE venv:
    ../sie-venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8901
Then open http://127.0.0.1:8901

Upload an order (text, voice note, chit photo, or PDF purchase order),
pick a customer, and watch the JSON record, the reply, the confidence
scores and the decision trace. Orders that bind money wait for a human:
press Approve to apply the stock change.
"""
import json
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "agent"))

from fastapi import FastAPI, File, Form, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse

from db import connect, all_skus  # noqa: E402
from pipeline import OrderDesk  # noqa: E402

app = FastAPI(title="WhatsApp Order Desk — Infer-a-thon Track 1")
DESK = None


def desk():
    global DESK
    if DESK is None:
        DESK = OrderDesk()
    return DESK


PAGE = """<!DOCTYPE html><html><head><meta charset="utf-8">
<title>WhatsApp Order Desk — Track 1 demo</title>
<style>body{font-family:system-ui,sans-serif;max-width:900px;margin:2em auto;
padding:0 1em}textarea{width:100%;height:90px}pre{background:#f4f4f4;
padding:1em;overflow:auto;white-space:pre-wrap}button{padding:.5em 1em;
margin:.3em 0}.row{margin:.6em 0}label{font-weight:600}</style></head>
<body><h1>WhatsApp Order Desk</h1>
<p>Infer-a-thon Track 1 — B2B FMCG distributor. Paste a Hinglish/Hindi/English
order, or upload a voice note / chit photo / PDF purchase order.</p>
<div class="row"><label>Customer</label><br><select id="cust"></select></div>
<div class="row"><label>Text order</label><br>
<textarea id="text" placeholder="e.g. Bhaiya, Maggi 12 wala box 2 chahiye aur Parle-G 20 packet bhi"></textarea></div>
<div class="row"><label>Or upload a file (voice .wav/.mp3, chit .png/.jpg, PO .pdf)</label><br>
<input type="file" id="file"></div>
<div class="row"><label><input type="checkbox" id="approve"> Approve immediately
(simulates the human approval gate)</label></div>
<button onclick="run()">Run agent</button>
<button onclick="approveLast()">Approve last order</button>
<h2>Result</h2><pre id="out">—</pre>
<script>
async function loadCust(){
  const r = await fetch('/customers'); const j = await r.json();
  document.getElementById('cust').innerHTML =
    j.map(c=>`<option value="${c.id}">${c.name} — ${c.city} (limit Rs ${c.credit_limit_inr}, outstanding Rs ${c.outstanding_inr})</option>`).join('');
}
loadCust();
let lastOrder=null;
async function run(){
  const fd = new FormData();
  fd.append('customer_id', document.getElementById('cust').value);
  fd.append('text', document.getElementById('text').value);
  fd.append('approve', document.getElementById('approve').checked);
  const f = document.getElementById('file').files[0];
  if(f) fd.append('file', f);
  const r = await fetch('/run', {method:'POST', body:fd});
  const j = await r.json(); lastOrder=j.order_id||null;
  document.getElementById('out').textContent = JSON.stringify(j,null,2);
}
async function approveLast(){
  if(!lastOrder){alert('no order yet');return;}
  const r = await fetch('/approve/'+lastOrder, {method:'POST'});
  document.getElementById('out').textContent = JSON.stringify(await r.json(),null,2);
}
</script></body></html>"""


@app.get("/", response_class=HTMLResponse)
def index():
    return PAGE


@app.get("/customers")
def customers():
    conn = connect()
    rows = conn.execute("SELECT * FROM customers").fetchall()
    return [dict(r) for r in rows]


@app.get("/catalog")
def catalog():
    conn = connect()
    return all_skus(conn)


@app.post("/run")
async def run(customer_id: str = Form(...),
              text: str = Form(""),
              approve: bool = Form(False),
              file: UploadFile = File(None)):
    d = desk()
    kind, payload = "text", text
    tmp = None
    try:
        if file is not None:
            suffix = os.path.splitext(file.filename or "")[1].lower()
            fd, tmp = tempfile.mkstemp(suffix=suffix)
            with os.fdopen(fd, "wb") as f:
                shutil.copyfileobj(file.file, f)
            if suffix in (".wav", ".mp3", ".ogg", ".m4a"):
                kind, payload = "voice", tmp
            elif suffix == ".pdf":
                kind, payload = "pdf", tmp
            else:
                kind, payload = "image", tmp
        record = d.process("ui", kind, payload, customer_id, approve=approve)
        return JSONResponse(record)
    finally:
        if tmp and os.path.exists(tmp):
            os.unlink(tmp)


@app.post("/approve/{order_id}")
def approve(order_id: str):
    """Approve an awaiting_approval order: apply the stock change."""
    d = desk()
    row = d.conn.execute(
        "SELECT * FROM orders WHERE order_id=?", (order_id,)).fetchone()
    if row is None:
        return JSONResponse({"error": "unknown order"}, status_code=404)
    payload = json.loads(row["payload_json"])
    decision = payload["decision"]
    if row["status"] != "awaiting_approval":
        return JSONResponse({"order_id": order_id, "status": row["status"],
                             "note": "not awaiting approval"})
    for ln in decision["lines"]:
        d.conn.execute("UPDATE skus SET stock = stock - ? WHERE code = ?",
                       (ln["qty_filled"], ln["code"]))
    d.conn.execute("UPDATE orders SET status='approved' WHERE order_id=?",
                   (order_id,))
    d.conn.commit()
    return {"order_id": order_id, "status": "approved",
            "total_inr": decision["facts"]["fillable_total_inr"]}
