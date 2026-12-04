import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";

let token = "";
let timer;
const el = (tag, text) => {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    return node;
};
async function request(path, data) {
    if (data && !token) {
        const session = await request("/session");
        token = session.session;
    }
    const response = await api.fetchApi("/ex-api"+path, data ? {
        method:"POST", headers:{"Content-Type":"application/json","X-EX-Session":token},
        body:JSON.stringify(data)
    } : {cache:"no-store"});
    if (!response.ok) {
        let error = "EX API request failed ("+response.status+")";
        if (response.status===403) token="";
        try { error=(await response.json()).error || error; } catch {}
        throw new Error(error);
    }
    return response.json();
}
const action = data => request("/action",data);
function render(root) {
    clearInterval(timer);
    const panel=el("div");
    Object.assign(panel.style,{padding:"12px",display:"flex",flexDirection:"column",gap:"9px",overflowY:"auto"});
    root.replaceChildren(panel);
    panel.append(el("h3","EX API — Accounts"));
    panel.append(el("small","Local ComfyUI only. Credentials are saved on this computer, never in the workflow."));
    const alias=el("input"); alias.value="default"; alias.placeholder="Account alias";
    const mode=el("select");
    for(const v of ["ChatGPT OAuth","API Key"]){const o=el("option",v);o.value=v;mode.append(o);}
    const message=el("div"); message.setAttribute("role","status");
    const accounts=el("div");
    const models=el("select"); models.style.width="100%";
    alias.addEventListener("input",()=>models.replaceChildren());
    mode.addEventListener("change",()=>models.replaceChildren());
    const base=el("input");base.value="https://api.openai.com/v1";base.placeholder="Base URL";
    const key=el("input");key.type="password";key.placeholder="API key";key.autocomplete="off";
    const status=async()=>{
        const data=await request("/accounts");
        accounts.replaceChildren();
        for(const a of data.chatgpt) {
            accounts.append(el("div",a.account+" — "+(a.connected?"Authorized locally":"Signed out")+(a.email?" ("+a.email+")":"")));
        }
        accounts.append(el("small","API aliases: "+data.api.join(", ")));
        if(data.login.state==="pending")message.textContent="Complete the OpenAI authorization in your browser.";
        if(data.login.state==="error")message.textContent=data.login.error;
        if(data.login.state==="connected")message.textContent="ChatGPT account connected: "+data.login.account;
        return data;
    };
    const btn=(label,fn)=>{const b=el("button",label);b.type="button";b.onclick=async()=>{
        b.disabled=true; try{await fn();}catch(e){message.textContent=e.message;}finally{b.disabled=false;}
    };return b;};
    panel.append(alias,mode,btn("Sign in with ChatGPT",async()=>{
        await action({action:"login",account:alias.value});
        message.textContent="Browser authorization started.";
    }),btn("Sign out",async()=>{
        if(!confirm("Sign out this ChatGPT account?"))return;
        const result=await action({action:"logout",account:alias.value});
        await status();
        message.textContent=result.revocation_confirmed?"Signed out.":"Local sign-out complete; revoke the app in ChatGPT settings.";
    }),base,key,btn("Save API account",async()=>{
        try{await action({action:"add-api",account:alias.value,base_url:base.value,api_key:key.value});}
        finally{key.value="";}
        await status();message.textContent="API account saved.";
    }),btn("Refresh accounts",status),accounts,btn("Fetch available models",async()=>{
        const data=await action({action:"models",account:alias.value,mode:mode.value});
        models.replaceChildren();
        for(const [id,label] of data.models){const opt=el("option",label+" ("+id+")");opt.value=id;models.append(opt);}
        message.textContent=data.models.length+" models available; verify vision/structured output support.";
    }),models,btn("Apply selected model to selected EX nodes",async()=>{
        if(!models.value)throw new Error("Fetch and select a model first.");
        let count=0;
        for(const n of Object.values(app.canvas?.selected_nodes||{})){
            if(!/^EX/.test(n.comfyClass||n.type||""))continue;
            const widgets=n.widgets||[];
            const model=widgets.find(w=>w.name==="model");
            const auth=widgets.find(w=>w.name==="auth_mode");
            const account=widgets.find(w=>w.name==="account");
            if(model&&auth&&account){model.value=models.value;auth.value=mode.value;account.value=alias.value;count++;}
        }
        app.canvas?.setDirty(true,true);
        message.textContent="Updated "+count+" selected review/text nodes.";
    }),message);
    const usage=el("a","Manage ChatGPT plan and credit permissions");usage.href="https://chatgpt.com/settings/usage";usage.target="_blank";usage.rel="noopener noreferrer";panel.append(usage);
    panel.append(el("hr"),el("h3","Quality workflow"));
    const prompt=el("textarea");prompt.rows=5;prompt.placeholder="Original generation prompt";
    const rules=el("textarea");rules.rows=4;rules.value="Check weapon geometry, anatomy, hands, composition and original requirements. Reject material defects; preserve valid perspective.";
    const asset=el("input");asset.value="asset";
    const imageAccount=el("input");imageAccount.value="default";imageAccount.placeholder="Image API alias";
    const imageModel=el("input");imageModel.value="gpt-image-2.6-sunburst";
    const reviewModel=el("input");reviewModel.placeholder="Vision model (or choose above)";
    const retry=el("input");retry.type="number";retry.min=0;retry.max=10;retry.value=2;
    const score=el("input");score.type="number";score.min=0;score.max=100;score.value=90;
    const redo=el("select");for(const v of ["edit","regenerate"]){const o=el("option",v);o.value=v;redo.append(o);}
    const field=(label,node)=>{const wrap=el("label");wrap.append(el("small",label),node);Object.assign(wrap.style,{display:"flex",flexDirection:"column",gap:"3px"});return wrap;};
    const make=()=>action({action:"workflow",spec:{prompt:prompt.value,review_model:reviewModel.value||models.value,
        asset_id:asset.value,image_model:imageModel.value,image_account:imageAccount.value,review_account:alias.value,
        review_auth:mode.value,rules:rules.value,retries:Number(retry.value),pass_score:Number(score.value),redo:redo.value}});
    panel.append(field("Original prompt",prompt),field("Review rules",rules),field("Asset ID",asset),field("Image API account",imageAccount),
        field("Image model",imageModel),field("Review model",reviewModel),field("Max retries",retry),field("Passing score",score),field("Redo mode",redo),
        btn("Load quality workflow",async()=>{
            if(typeof app.loadApiJson!=="function")throw new Error("Use Download API workflow on this frontend.");
            if(!confirm("Load the quality workflow into the canvas? Save your current workflow first."))return;
            const result=await make();
            await app.loadApiJson(result.workflow,"EX quality workflow");
            message.textContent="Workflow loaded. Review settings before running paid requests.";
        }),btn("Download API workflow",async()=>{
            const result=await make();
            const url=URL.createObjectURL(new Blob([JSON.stringify(result.workflow,null,2)],{type:"application/json"}));
            const a=el("a");a.href=url;a.download="ex-quality.api.json";a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
        }));
    status().catch(e=>message.textContent=e.message);
    timer=setInterval(()=>{
        if(!panel.isConnected){clearInterval(timer);return;}
        if(message.textContent.includes("authorization")||message.textContent.includes("Authorization"))
            status().catch(e=>message.textContent=e.message);
    },3000);
}
app.registerExtension({
    name:"EX.API.Accounts",
    setup(){
        app.extensionManager.registerSidebarTab({
            id:"ex-api-accounts",icon:"icon-[lucide--settings]",title:"EX API",tooltip:"EX API accounts & quality workflows",
            type:"custom",render
        });
    }
});
