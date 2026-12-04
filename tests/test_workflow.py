import importlib.util
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

spec=importlib.util.spec_from_file_location("ex_workflow_test",Path(__file__).parents[1]/"__init__.py")
m=importlib.util.module_from_spec(spec)
sys.modules[spec.name]=m
spec.loader.exec_module(m)
from ex_workflow_test import ex_workflow as w, ex_routes as routes


def simulate(graph, save, verdicts):
    cache={}
    calls=[]
    def resolve(v):
        if isinstance(v,list):
            return evaluate(v[0])[v[1]]
        return v
    def evaluate(key):
        if key in cache:
            return cache[key]
        n=graph[key]
        k=n["class_type"]; p=n["inputs"]
        if k=="ComfySwitchNode":
            out=(resolve(p["on_true"] if resolve(p["switch"]) else p["on_false"]),)
        else:
            data={a:resolve(b) for a,b in p.items()}
            if k in ("EXOpenAIImageGenerate","EXOpenAIImageEdit"):
                calls.append(k)
                out=("candidate_"+str(len(calls)),)
            elif k=="EXAIImageQualityCheck":
                calls.append(k)
                passed=next(verdicts)
                out=(passed,95 if passed else 50,"" if passed else "fix","[]" if passed else '["bad"]',data["image"])
            elif k=="EXQualityRepairPrompt":
                out=w.EXQualityRepairPrompt().combine(**data)
            elif k=="EXQualityOutput":
                out=w.EXQualityOutput().route(**data)
            elif k=="SaveImage":
                out=(data["filename_prefix"],data["images"])
            else:
                raise AssertionError(k)
        cache[key]=out
        return out
    return evaluate(save),calls


class WorkflowTests(unittest.TestCase):
    def graph(self,**kwargs):
        return w.build_workflow("hero","vision",nonce=42,**kwargs)

    def test_pass_skips_all_paid_retries(self):
        g,s=self.graph(retries=4)
        result,calls=simulate(g,s,iter([True]))
        self.assertTrue(result[0].startswith("approved/"))
        self.assertEqual(len(calls),2)

    def test_repair_then_pass(self):
        g,s=self.graph(retries=3)
        result,calls=simulate(g,s,iter([False,True]))
        self.assertTrue(result[0].startswith("approved/"))
        self.assertEqual(calls.count("EXOpenAIImageEdit"),1)
        self.assertEqual(calls.count("EXAIImageQualityCheck"),2)

    def test_reject_after_limit(self):
        g,s=self.graph(retries=2,redo="regenerate")
        result,calls=simulate(g,s,iter([False,False,False]))
        self.assertTrue(result[0].startswith("rejected/"))
        self.assertEqual(calls.count("EXOpenAIImageGenerate"),3)

    def test_no_retry(self):
        g,s=self.graph(retries=0)
        result,calls=simulate(g,s,iter([False]))
        self.assertTrue(result[0].startswith("rejected/"))
        self.assertEqual(len(calls),2)

    def test_billing_and_nonce(self):
        g,_=self.graph(retries=2)
        image=[n["inputs"] for n in g.values() if n["class_type"] in ("EXOpenAIImageGenerate","EXOpenAIImageEdit")]
        audit=[n["inputs"] for n in g.values() if n["class_type"]=="EXAIImageQualityCheck"]
        self.assertEqual(len(set(x["run_nonce"] for x in image)),3)
        self.assertTrue(all(x["auth_mode"]=="ChatGPT OAuth" for x in audit))
        self.assertTrue(all("api_account" in x for x in image))

    def test_invalid_id(self):
        with self.assertRaises(ValueError):
            self.graph(asset_id="../escape")

    def test_local_guard(self):
        def req(peer="127.0.0.1",host="localhost:8188",origin="http://localhost:8188",extra=None):
            h={"Origin":origin} if origin else {}
            h.update(extra or {})
            return SimpleNamespace(host=host,headers=h,transport=SimpleNamespace(get_extra_info=lambda _: (peer,1)))
        self.assertTrue(routes.is_local(req(),True))
        self.assertFalse(routes.is_local(req(peer="192.0.2.1"),True))
        self.assertFalse(routes.is_local(req(host="evil.test"),True))
        self.assertFalse(routes.is_local(req(origin="https://evil.test"),True))
        self.assertFalse(routes.is_local(req(origin=None),True))
        self.assertFalse(routes.is_local(req(extra={"X-Forwarded-For":"1.2.3.4"}),True))
