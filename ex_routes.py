"""Local-only management endpoints on the existing ComfyUI server."""
import asyncio
import ipaddress
import secrets
import time
from urllib.parse import urlsplit

from aiohttp import web
from . import ex_auth, ex_workflow

_sessions={}
_login_task=None
_login_result={"state":"idle"}


def is_local(request, mutation=False):
    try:
        peer=request.transport.get_extra_info("peername")
        if not peer or not ipaddress.ip_address(peer[0]).is_loopback:
            return False
        # No reverse-proxied management or DNS rebinding.
        if any(h in request.headers for h in ("Forwarded","X-Forwarded-For","X-Forwarded-Host")):
            return False
        host=urlsplit("http://"+request.host)
        if host.hostname not in ("localhost","127.0.0.1","::1") or host.username or host.password:
            return False
        origin=request.headers.get("Origin")
        if origin:
            u=urlsplit(origin)
            if u.scheme not in ("http","https") or u.netloc != request.host or u.path not in ("","/"):
                return False
        if mutation and not origin:
            return False
        if request.headers.get("Sec-Fetch-Site") not in (None,"same-origin","none"):
            return False
        return True
    except (ValueError,AttributeError,TypeError):
        return False


def reply(data,status=200):
    return web.json_response(data,status=status,headers={"Cache-Control":"no-store","X-Content-Type-Options":"nosniff"})


def _guard(request,mutation=False):
    if not is_local(request,mutation):
        raise web.HTTPForbidden(text="EX API account management is local-only.")
    if mutation:
        token=request.headers.get("X-EX-Session","")
        expiry=_sessions.get(token,0)
        if expiry <= time.monotonic():
            raise web.HTTPForbidden(text="EX API session expired. Reload the panel.")
        if request.content_type!="application/json":
            raise web.HTTPUnsupportedMediaType()


def _api_aliases():
    data=ex_auth._read(ex_auth._root()/"api-accounts.json",{})
    return sorted(set(["default",*data.get("accounts",{}).keys()]))


async def session(request):
    _guard(request)
    now=time.monotonic()
    for key in list(_sessions):
        if _sessions[key]<=now:
            del _sessions[key]
    if len(_sessions)>=256:
        _sessions.pop(next(iter(_sessions)))
    token=secrets.token_urlsafe(32)
    _sessions[token]=now+3600
    return reply({"session":token})


async def accounts(request):
    _guard(request)
    try:
        # Do not block status on an account lock held during browser login.
        if _login_task and not _login_task.done():
            return reply({"login":_login_result,"chatgpt":[],"api":[]})
        rows=await asyncio.to_thread(ex_auth.status)
        aliases=await asyncio.to_thread(_api_aliases)
        return reply({"chatgpt":rows,"api":aliases,"login":_login_result})
    except Exception:
        return reply({"error":"Unable to read local account metadata."},500)


async def _login(alias,reconsent):
    global _login_result
    try:
        await asyncio.to_thread(ex_auth.login,alias,reconsent)
        _login_result={"state":"connected","account":alias}
    except ex_auth.AuthError as exc:
        _login_result={"state":"error","error":str(exc)}
    except Exception:
        _login_result={"state":"error","error":"Authorization failed. Check the local CLI."}


async def action(request):
    global _login_task,_login_result
    _guard(request,True)
    try:
        data=await request.json()
        if not isinstance(data,dict):
            raise ValueError()
        op=data.get("action")
        if op=="workflow":
            spec=data.get("spec",{})
            allowed={"prompt","review_model","asset_id","image_model","image_account","review_account","review_auth","size","quality","rules","pass_score","retries","redo"}
            if not isinstance(spec,dict) or set(spec)-allowed:
                raise ValueError()
            graph,save=ex_workflow.build_workflow(**spec)
            return reply({"workflow":graph,"save_node":save})
        alias=ex_auth._name(data.get("account","default"))
        if _login_task and not _login_task.done():
            return reply({"error":"A login is already in progress."},409)
        if op=="login":
            _login_result={"state":"pending","account":alias}
            _login_task=asyncio.create_task(_login(alias,data.get("reconsent") is True))
            return reply(_login_result,202)
        if op=="logout":
            confirmed=await asyncio.to_thread(ex_auth.logout,alias)
            return reply({"revocation_confirmed":confirmed})
        if op=="models":
            if data.get("mode")=="API Key":
                key,base,_=await asyncio.to_thread(ex_auth.api_credentials,alias)
                response=await asyncio.to_thread(ex_auth._json_request,"GET",base+"/models",auth=ex_auth.Bearer(key))
                return reply({"models":[[x["id"],x["id"]] for x in response.get("data",[]) if x.get("id")]})
            return reply({"models":await asyncio.to_thread(ex_auth.models,alias)})
        if op=="add-api":
            key=data.get("api_key","")
            base=data.get("base_url",ex_auth.RESOURCE)
            if not isinstance(key,str) or not key.strip() or not isinstance(base,str):
                raise ValueError()
            u=urlsplit(base)
            if not u.hostname or u.username or u.password or u.query or u.fragment or not (u.scheme=="https" or (u.scheme=="http" and u.hostname in ("localhost","127.0.0.1","::1"))):
                raise ValueError()
            def save_api():
                path=ex_auth._root()/"api-accounts.json"
                with ex_auth._lock(path):
                    cfg=ex_auth._read(path,{"accounts":{}})
                    cfg.setdefault("accounts",{})[alias]={"api_key":key.strip(),"base_url":base.rstrip("/")}
                    ex_auth._write(path,cfg)
            await asyncio.to_thread(save_api)
            return reply({"saved":alias})
        return reply({"error":"Unknown action."},400)
    except (ValueError,TypeError):
        return reply({"error":"Invalid EX API request."},400)
    except ex_auth.AuthError as exc:
        return reply({"error":str(exc)},400)
    except Exception:
        return reply({"error":"EX API operation failed. Check local configuration."},500)


def register():
    from server import PromptServer
    routes=PromptServer.instance.routes
    routes.get("/ex-api/session")(session)
    routes.get("/ex-api/accounts")(accounts)
    routes.post("/ex-api/action")(action)
