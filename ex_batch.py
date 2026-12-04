"""Sequential, restart-safe manifest runner using the existing local ComfyUI API."""
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import secrets
import tempfile
import time
from urllib.parse import quote,urlsplit
import uuid

import requests
from filelock import FileLock

from ex_workflow import build_workflow,safe_id


class BatchError(RuntimeError):
    pass


class InvalidPrompt(BatchError):
    pass


def digest(obj):
    return hashlib.sha256(json.dumps(obj,sort_keys=True,ensure_ascii=False,
                                     separators=(",",":"),allow_nan=False).encode()).hexdigest()


def load_manifest(path):
    path=Path(path)
    if path.suffix.lower()==".csv":
        with path.open(encoding="utf-8-sig",newline="") as f:
            rows=list(csv.DictReader(f))
    else:
        rows=json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(rows,list) or not rows:
        raise BatchError("Manifest must be a nonempty list or CSV with id and prompt columns.")
    seen=set()
    for row in rows:
        if not isinstance(row,dict):
            raise BatchError("Invalid manifest row.")
        key=safe_id(row.get("id"))
        if key in seen:
            raise BatchError("Duplicate ID: "+key)
        seen.add(key)
        if not isinstance(row.get("prompt"),str) or not row["prompt"].strip():
            raise BatchError("Missing prompt: "+key)
    return rows


def atomic_write(path,data):
    fd,name=tempfile.mkstemp(dir=path.parent,prefix=".batch-")
    try:
        with os.fdopen(fd,"w",encoding="utf-8") as f:
            json.dump(data,f,indent=2,ensure_ascii=False,allow_nan=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(name,path)
        if os.name=="posix":
            d=os.open(path.parent,os.O_RDONLY)
            try:
                os.fsync(d)
            finally:
                os.close(d)
    finally:
        if os.path.exists(name):
            os.unlink(name)


class Client:
    def __init__(self,base):
        u=urlsplit(base)
        if (u.scheme not in ("http","https") or u.hostname not in ("127.0.0.1","localhost","::1")
                or u.username or u.password or u.query or u.fragment or u.path not in ("","/")):
            raise BatchError("Batch runner requires a direct local ComfyUI URL.")
        self.base=base.rstrip("/")
        self.session=requests.Session()
        self.session.trust_env=False

    def request(self,method,path,body=None):
        try:
            with self.session.request(method,self.base+path,json=body,timeout=(10,60),allow_redirects=False) as r:
                if method=="POST" and path=="/prompt" and r.status_code==400:
                    # Only a structured validation failure is known to be pre-execution.
                    try:
                        data=r.json()
                        if data.get("error") and "node_errors" in data:
                            raise InvalidPrompt("ComfyUI rejected the graph before execution. Check installed node versions and parameters.")
                    except (ValueError,AttributeError):
                        pass
                if not 200<=r.status_code<300:
                    raise BatchError(f"ComfyUI HTTP {r.status_code}; submission state may be uncertain.")
                data=r.json()
                if not isinstance(data,dict):
                    raise ValueError()
                return data
        except (requests.RequestException,ValueError):
            raise BatchError("ComfyUI connection/response failure. Resume the same journal; do not resubmit blindly.") from None

    def submit(self,graph,prompt_id):
        response=self.request("POST","/prompt",{"prompt":graph,"prompt_id":prompt_id,
                                                  "client_id":"ex-api-batch",
                                                  "extra_data":{"ex_batch_id":prompt_id}})
        value=response.get("prompt_id")
        try:
            return str(uuid.UUID(value))
        except (ValueError,TypeError,AttributeError):
            raise BatchError("Invalid prompt receipt; reconcile before resubmitting.") from None

    def history(self,prompt_id):
        return self.request("GET","/history/"+quote(prompt_id,safe="")).get(prompt_id)

    def locate(self,record):
        # Modern ComfyUI accepts a client-generated UUID. Older versions may mint their own.
        # Reconcile by the unique job ID, graph nonce, and asset ID, without sending another request.
        match=[]
        def matches(item):
            if not isinstance(item,(list,tuple)) or len(item)<4:
                return False
            meta=item[3]
            if isinstance(meta,dict) and meta.get("ex_batch_id")==record["job_id"]:
                return True
            graph=item[2]
            if isinstance(graph,dict):
                return any(n.get("class_type")=="EXQualityOutput" and
                           n.get("inputs",{}).get("run_nonce")==record["nonce"] and
                           n.get("inputs",{}).get("asset_id")==record["asset_id"]
                           for n in graph.values() if isinstance(n,dict))
            return False
        q=self.request("GET","/queue")
        for item in q.get("queue_running",[])+q.get("queue_pending",[]):
            if matches(item):
                match.append(item[1])
        for pid,item in self.request("GET","/history?max_items=200").items():
            if isinstance(item,dict) and matches(item.get("prompt")):
                match.append(pid)
        match=list(set(match))
        if len(match)>1:
            raise BatchError("Multiple matching jobs; inspect ComfyUI history manually.")
        return match[0] if match else None

    def wait(self,prompt_id,deadline):
        while time.monotonic()<deadline:
            result=self.history(prompt_id)
            if result is not None:
                return result
            time.sleep(2)
        raise BatchError("Wait limit reached; task may still be queued or running. Resume the same journal.")


def result_record(history,save_id,asset_id,nonce):
    status=history.get("status",{})
    if status.get("status_str")!="success" or not status.get("completed"):
        raise BatchError("Workflow failed or was interrupted; do not silently regenerate.")
    images=history.get("outputs",{}).get(save_id,{}).get("images",[])
    if len(images)!=1:
        raise BatchError("Expected exactly one saved output; inspect history.")
    image=images[0]
    folder=image.get("subfolder","").replace("\\","/")
    name=image.get("filename","")
    if (folder not in ("approved","rejected") or image.get("type")!="output"
            or not name.startswith(f"{asset_id}_{nonce}_") or "/" in name or "\\" in name):
        raise BatchError("Saved output does not match this job; inspect history.")
    return folder,folder+"/"+name


def run_batch(rows,settings,journal_path,client,wait_seconds=7200,execute=False):
    # Validate all jobs before submitting the first paid request.
    ids=set()
    for row in rows:
        key=safe_id(row["id"])
        if key in ids:
            raise BatchError("Duplicate asset ID.")
        ids.add(key)
        build_workflow(row["prompt"],asset_id=key,nonce=0,**settings)
    fingerprint=digest({"rows":rows,"settings":settings,"server":client.base})
    journal_path=Path(journal_path)
    if not execute:
        print(json.dumps({"dry_run":True,"assets":len(rows),
                          "max_image_requests":len(rows)*(1+settings.get("retries",2)),
                          "max_review_requests":len(rows)*(1+settings.get("retries",2))},indent=2))
        return
    journal_path.parent.mkdir(parents=True,exist_ok=True)
    with FileLock(str(journal_path)+".lock",timeout=0):
        if journal_path.exists():
            state=json.loads(journal_path.read_text(encoding="utf-8"))
            if state.get("fingerprint")!=fingerprint or state.get("version")!=1:
                raise BatchError("Manifest/settings/server differ from this journal. Use a different journal intentionally.")
        else:
            state={"version":1,"fingerprint":fingerprint,"jobs":{}}
            atomic_write(journal_path,state)
        for row in rows:
            key=row["id"]
            rec=state["jobs"].get(key)
            if rec and rec["state"] in ("approved","rejected"):
                print(key,rec["state"],"already recorded",flush=True)
                continue
            if rec and rec["state"] in ("failed","invalid"):
                raise BatchError(key+" requires explicit manual investigation. No automatic resubmission.")
            if rec is None:
                rec={"asset_id":key,"nonce":secrets.randbelow(2**48),
                     "job_id":str(uuid.uuid4()),"state":"submitting"}
                state["jobs"][key]=rec
                graph,save=build_workflow(row["prompt"],asset_id=key,nonce=rec["nonce"],**settings)
                rec["save_node"]=save
                atomic_write(journal_path,state) # durable intent before the request
                try:
                    rec["prompt_id"]=client.submit(graph,rec["job_id"])
                except InvalidPrompt:
                    rec["state"]="invalid"
                    atomic_write(journal_path,state)
                    raise
                rec["state"]="queued"
                atomic_write(journal_path,state)
            else:
                pid=rec.get("prompt_id") or rec["job_id"]
                if client.history(pid) is None:
                    pid=client.locate(rec)
                if not pid:
                    raise BatchError(key+" has uncertain submission state. Check saved output and history; no automatic retry.")
                rec["prompt_id"]=pid
                rec["state"]="queued"
                atomic_write(journal_path,state)
            history=client.wait(rec["prompt_id"],time.monotonic()+wait_seconds)
            try:
                disposition,output=result_record(history,rec["save_node"],key,rec["nonce"])
            except BatchError:
                rec["state"]="failed"
                atomic_write(journal_path,state)
                raise
            rec.update(state=disposition,output=output)
            atomic_write(journal_path,state)
            print(key,disposition,output,flush=True)
        counts={k:sum(r["state"]==k for r in state["jobs"].values()) for k in ("approved","rejected")}
        print(json.dumps(counts,ensure_ascii=False),flush=True)


def main():
    p=argparse.ArgumentParser(description="EX API local ComfyUI manifest runner")
    p.add_argument("manifest")
    p.add_argument("--journal",required=True)
    p.add_argument("--review-model",required=True)
    p.add_argument("--server",default="http://127.0.0.1:8188")
    p.add_argument("--image-model",default="gpt-image-2.6-sunburst")
    p.add_argument("--image-account",default="default")
    p.add_argument("--review-account",default="default")
    p.add_argument("--review-auth",choices=["ChatGPT OAuth","API Key"],default="ChatGPT OAuth")
    p.add_argument("--size",default="1024x1536")
    p.add_argument("--quality",default="medium")
    p.add_argument("--retries",type=int,default=2)
    p.add_argument("--pass-score",type=int,default=90)
    p.add_argument("--redo",choices=["edit","regenerate"],default="edit")
    p.add_argument("--rules-file")
    p.add_argument("--wait-seconds",type=int,default=7200)
    p.add_argument("--execute",action="store_true",help="Submit paid image requests; default is dry run.")
    args=p.parse_args()
    try:
        if args.wait_seconds<1:
            raise ValueError("wait-seconds must be positive")
        settings={k:getattr(args,k) for k in ("review_model","image_model","image_account","review_account",
                   "review_auth","size","quality","retries","pass_score","redo")}
        if args.rules_file:
            settings["rules"]=Path(args.rules_file).read_text(encoding="utf-8")
        run_batch(load_manifest(args.manifest),settings,args.journal,Client(args.server),args.wait_seconds,args.execute)
    except (BatchError,ValueError,OSError) as exc:
        p.exit(1,str(exc)+"\n")


if __name__=="__main__":
    main()
