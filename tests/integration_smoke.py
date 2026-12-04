"""Real ComfyUI runtime smoke test with fake local provider, never real API calls."""
import argparse
import base64
import io
import json
import os
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import uuid

from PIL import Image
import requests

sys.path.insert(0,str(Path(__file__).parents[1]))
from ex_workflow import build_workflow
from ex_batch import Client,result_record

buf=io.BytesIO()
Image.new("RGB",(32,32),(128,80,40)).save(buf,format="PNG")
PNG=base64.b64encode(buf.getvalue()).decode("ascii")
verdicts=deque([True,False,True,False,False,False])
calls=[]


class Provider(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length","0")))
        assert self.headers.get("Authorization")=="Bearer offline-test-only"
        if self.path in ("/v1/images/generations","/v1/images/edits"):
            calls.append(self.path.rsplit("/",1)[1])
            payload=json.dumps({"data":[{"b64_json":PNG}]}).encode()
            content_type="application/json"
        elif self.path=="/v1/responses":
            calls.append("review")
            passed=verdicts.popleft()
            result={"passed":passed,"score":95 if passed else 50,
                    "issues":[] if passed else ["bad geometry"],"repair_prompt":"" if passed else "Fix geometry"}
            event={"type":"response.completed","response":{"status":"completed","output":[
                {"type":"message","content":[{"type":"output_text","text":json.dumps(result)}]}]}}
            payload=("data: "+json.dumps(event)+"\n\n").encode()
            content_type="text/event-stream"
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type",content_type)
        self.send_header("Content-Length",str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--comfy-dir",required=True)
    args=parser.parse_args()
    comfy=Path(args.comfy_dir).resolve()
    plugin=Path(__file__).parents[1].resolve()
    target=comfy/"custom_nodes"/"comfyui-ex-api"
    if not target.exists():
        target.symlink_to(plugin,target_is_directory=True)
    port=8189
    server=ThreadingHTTPServer(("127.0.0.1",0),Provider)
    thread=threading.Thread(target=server.serve_forever,daemon=True)
    thread.start()
    with tempfile.TemporaryDirectory() as temp:
        root=Path(temp)
        env={**os.environ,"EX_OPENAI_API_KEY":"offline-test-only",
             "EX_OPENAI_BASE_URL":f"http://127.0.0.1:{server.server_port}/v1",
             "HOME":str(root)}
        log=root/"comfy.log"
        with log.open("w") as out:
            process=subprocess.Popen([sys.executable,str(comfy/"main.py"),"--cpu","--listen","127.0.0.1",
                                      "--port",str(port),"--output-directory",str(root/"output"),
                                      "--disable-auto-launch"],cwd=comfy,env=env,stdout=out,stderr=subprocess.STDOUT)
        try:
            base=f"http://127.0.0.1:{port}"
            deadline=time.monotonic()+180
            while time.monotonic()<deadline:
                if process.poll() is not None:
                    raise RuntimeError("ComfyUI exited before startup")
                try:
                    response=requests.get(base+"/object_info/ComfySwitchNode",timeout=5)
                    if response.ok and "ComfySwitchNode" in response.json():
                        break
                except (requests.RequestException,ValueError):
                    pass
                time.sleep(2)
            else:
                raise RuntimeError("ComfyUI or native switch not ready")
            client=Client(base)
            for index,(expected,expected_calls) in enumerate([
                ("approved",["generations","review"]),
                ("approved",["generations","review","edits","review"]),
                ("rejected",["generations","review","edits","review","edits","review"])
            ]):
                start=len(calls)
                asset=f"smoke_{index}"
                graph,save=build_workflow("draw a hero","test-vision",asset_id=asset,
                                         image_model="test-image",review_auth="API Key",nonce=100+index,
                                         retries=2)
                pid=client.submit(graph,str(uuid.uuid4()))
                history=client.wait(pid,time.monotonic()+120)
                actual,path=result_record(history,save,asset,100+index)
                assert actual==expected,(actual,expected)
                assert calls[start:]==expected_calls,(calls[start:],expected_calls)
                assert (root/"output"/path).is_file(),path
                print("ComfyUI real graph:",asset,actual,calls[start:],flush=True)
            assert not verdicts
            print("Real ComfyUI graph smoke passed; no external API requests.",flush=True)
        finally:
            process.terminate()
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
            print(log.read_text(errors="replace")[-20000:],flush=True)
            server.shutdown()


if __name__=="__main__":
    main()
