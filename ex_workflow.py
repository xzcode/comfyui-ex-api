"""Build bounded native ComfyUI lazy-switch image quality workflows.
The API graph can also be imported into the frontend by the EX API panel.
"""
import re
import secrets


def safe_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,95}", value):
        raise ValueError("Asset ID must be 1-96 ASCII letters, numbers, underscores or hyphens.")
    return value


def build_workflow(prompt, review_model, asset_id="asset", image_model="gpt-image-2.6-sunburst",
                   image_account="default", review_account="default", review_auth="ChatGPT OAuth",
                   size="1024x1536", quality="medium", rules="Check anatomy, geometry, requested content and composition. Reject material defects, not valid perspective.",
                   pass_score=90, retries=2, redo="edit", nonce=None):
    safe_id(asset_id)
    if not isinstance(prompt, str) or not prompt.strip() or not isinstance(review_model,str) or not review_model.strip():
        raise ValueError("Prompt and review model are required.")
    for account in (image_account, review_account):
        if not isinstance(account, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", account):
            raise ValueError("Invalid account alias.")
    if not isinstance(image_model, str) or not image_model.strip() or not isinstance(rules, str) or not rules.strip():
        raise ValueError("Image model and review rules are required.")
    if not isinstance(size, str) or (size != "auto" and not re.fullmatch(r"[1-9]\d*x[1-9]\d*", size)):
        raise ValueError("Size must be auto or WIDTHxHEIGHT.")
    if quality not in ("auto", "low", "medium", "high", "xhigh", "max"):
        raise ValueError("Invalid image quality.")
    if type(retries) is not int or not 0 <= retries <= 10:
        raise ValueError("Retries must be an integer from 0 to 10.")
    if type(pass_score) is not int or not 0 <= pass_score <= 100:
        raise ValueError("Passing score must be an integer from 0 to 100.")
    if review_auth not in ("ChatGPT OAuth", "API Key") or redo not in ("edit", "regenerate"):
        raise ValueError("Invalid review authentication or redo mode.")
    nonce = secrets.randbelow(2**48) if nonce is None else nonce
    if type(nonce) is not int or not 0 <= nonce < 2**48:
        raise ValueError("Invalid workflow nonce.")
    graph = {}
    def node(kind, title, **inputs):
        key = str(len(graph)+1)
        graph[key] = {"class_type":kind,"inputs":inputs,"_meta":{"title":title}}
        return key
    def ref(key, index=0):
        return [key,index]
    def image_args(i):
        return dict(model=image_model,size=size,quality=quality,complexity="default",
                    background="default",output_format="png",run_nonce=nonce*16+i,api_account=image_account)
    def review(candidate,i):
        return node("EXAIImageQualityCheck",f"Quality check {i+1}",image=candidate,
                    auth_mode=review_auth,account=review_account,model=review_model,
                    reasoning_effort="default",run_nonce=nonce*16+i,
                    original_prompt=prompt,review_rules=rules,pass_score=pass_score)
    initial = node("EXOpenAIImageGenerate","Generate candidate",prompt=prompt,**image_args(0))
    check = review(ref(initial),0)
    state = {"passed":ref(check,0),"score":ref(check,1),"repair":ref(check,2),
             "issues":ref(check,3),"image":ref(check,4)}
    for i in range(1,retries+1):
        correction=node("EXQualityRepairPrompt",f"Correction {i}",original=prompt,correction=state["repair"])
        if redo=="edit":
            candidate=node("EXOpenAIImageEdit",f"Repair {i}",image=state["image"],prompt=ref(correction),**image_args(i))
        else:
            candidate=node("EXOpenAIImageGenerate",f"Regenerate {i}",prompt=ref(correction),**image_args(i))
        check=review(ref(candidate),i)
        # Every paid dependency of the failure branch is reachable only via a lazy switch.
        state={name:ref(node("ComfySwitchNode",f"Keep accepted {name} {i}",switch=state["passed"],
                            on_true=old,on_false=ref(check,index)))
               for index,(name,old) in enumerate(state.items())}
    route=node("EXQualityOutput","Route approved / rejected",passed=state["passed"],
               score=state["score"],issues_json=state["issues"],asset_id=asset_id,run_nonce=nonce)
    save=node("SaveImage","Save final candidate",images=state["image"],filename_prefix=ref(route,0))
    return graph,save


class EXQualityRepairPrompt:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required":{"original":("STRING",{"multiline":True}),"correction":("STRING",{"multiline":True})}}
    RETURN_TYPES=("STRING",)
    FUNCTION="combine"
    CATEGORY="EX API/Workflow"
    def combine(self,original,correction):
        if not correction.strip():
            raise ValueError("EX API: empty correction")
        return (original+"\n\nCorrect the following quality defects while preserving the original requirements:\n"+correction,)


class EXQualityOutput:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required":{"passed":("BOOLEAN",),"score":("INT",{"min":0,"max":100}),
                            "issues_json":("STRING",),"asset_id":("STRING",{"default":"asset"}),
                            "run_nonce":("INT",{"default":0,"min":0,"max":2**48-1,"control_after_generate":True})}}
    RETURN_TYPES=("STRING","BOOLEAN","INT","STRING")
    RETURN_NAMES=("filename_prefix","passed","score","issues_json")
    FUNCTION="route"
    CATEGORY="EX API/Workflow"
    def route(self,passed,score,issues_json,asset_id,run_nonce):
        folder="approved" if passed else "rejected"
        return (f"{folder}/{safe_id(asset_id)}_{run_nonce}",passed,score,issues_json)


NODE_CLASS_MAPPINGS={"EXQualityRepairPrompt":EXQualityRepairPrompt,"EXQualityOutput":EXQualityOutput}
NODE_DISPLAY_NAME_MAPPINGS={"EXQualityRepairPrompt":"EX Quality Repair Prompt","EXQualityOutput":"EX Quality Output"}
