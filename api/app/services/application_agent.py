"""平台自动投递 Agent。

复用项目启动的已登录 CDP Chrome，根据岗位来源分派到平台适配逻辑。BOSS 直聘
发送首条沟通文案并发送站内简历；智联招聘使用用户在站内配置的在线简历。页面出现登录、验证码、
需要选择简历或未知状态时不会盲点，而是把 AgentTask 置为 WAITING_USER。
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime

from app.models.application import Application
from app.models.job import Job
from app.services import agent_service, application_service

logger = logging.getLogger(__name__)

SUPPORTED_PLATFORM_APPLY = frozenset({"zhipin", "zhaopin"})
PLATFORM_NAMES = {"zhipin": "BOSS 直聘", "zhaopin": "智联招聘"}


class UserInterventionRequired(RuntimeError):
    """需要用户在已登录浏览器中处理后才能继续。"""


class ApplicationAgentError(RuntimeError):
    """自动投递不可恢复失败。"""


def platform_apply_supported(platform: str | None) -> bool:
    return platform in SUPPORTED_PLATFORM_APPLY


def platform_name(platform: str | None) -> str:
    return PLATFORM_NAMES.get(platform or "", platform or "招聘平台")


def platform_sends_contact_message(platform: str | None) -> bool:
    return platform == "zhipin"


def platform_sends_resume(platform: str | None) -> bool:
    """平台投递是否需要在站内发送简历。"""
    return platform in SUPPORTED_PLATFORM_APPLY


def build_contact_message(app: Application | None, job: Job, profile=None) -> str:
    """生成可编辑的首条沟通话术，不把简历隐私直接发给平台。"""
    name = (getattr(profile, "name", None) if profile else None) or ""
    title = job.title or "该岗位"
    introduction = f"我是{name}，" if name else ""
    message = f"您好，{introduction}对贵司的「{title}」岗位很感兴趣，希望有机会进一步沟通。"
    highlights = []
    years = getattr(profile, "years_of_experience", None) if profile else None
    if years:
        highlights.append(f"{years}年相关经验")
    skills = [skill.name for skill in (getattr(profile, "skills", None) or []) if skill.name][:3]
    if skills:
        highlights.append(f"熟悉{'、'.join(skills)}")
    if highlights:
        message += f"我有{'，'.join(highlights)}。"
    return message[:500]


def _page_script() -> str:
    """返回一次页面状态探测/点击脚本。"""
    return rf"""
(() => {{
  const text = (el) => (el?.innerText || el?.textContent || '').replace(/\s+/g, ' ').trim();
  const visible = (el) => !!el && !!(el.offsetWidth || el.offsetHeight || el.getClientRects().length);
  const body = text(document.body);
  const captcha = ['.geetest_panel', '.geetest_holder', '.verify-wrap', '.security-auth', '.slide-verify']
    .some((s) => visible(document.querySelector(s))) || /滑动验证|安全验证|图形验证码/.test(body);
  if (captcha) return JSON.stringify({{state: 'WAITING_USER', reason: '页面需要验证码或安全验证'}});
  const login = document.querySelector('.login-layer, .sign-wrap, .login-register');
  if (visible(login) && !document.querySelector('.btn-startchat, .btn-interest'))
    return JSON.stringify({{state: 'WAITING_USER', reason: '请先在调试浏览器登录 BOSS 直聘'}});

  const candidates = Array.from(document.querySelectorAll('a,button,[role="button"]'))
    .filter(visible)
    .filter((el) => /立即沟通|立即投递|马上沟通/.test(text(el)));
  const action = candidates[0] || document.querySelector('.btn-startchat, .btn-interest, .btn-apply');
  if (!action) return JSON.stringify({{state: 'NO_ACTION', reason: '未找到可投递按钮'}});
  action.click();
  return JSON.stringify({{state: 'CLICKED'}});
}})()
"""


def _message_script(message: str) -> str:
    encoded = json.dumps(message, ensure_ascii=False)
    return rf"""
(() => {{
  const value = {encoded};
  const input = document.querySelector('.dialog-container textarea, .dialog-container .input-area, textarea.input-area, [contenteditable="true"]');
  if (!input) return JSON.stringify({{state: 'WAITING_USER', reason: '沟通窗口未出现，请确认页面状态'}});
  if ('value' in input) {{
    const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')?.set;
    if (setter) setter.call(input, value); else input.value = value;
  }} else input.textContent = value;
  input.dispatchEvent(new Event('input', {{bubbles: true}}));
  const send = Array.from(document.querySelectorAll('.send-message,button,a,[role="button"]'))
    .find((el) => /发送|确认沟通/.test(el.innerText || '') && !el.classList.contains('disable'));
  if (!send) return JSON.stringify({{state: 'WAITING_USER', reason: '请检查沟通内容后手动点击发送'}});
  send.click();
  return JSON.stringify({{state: 'SUBMITTED'}});
}})()
"""


async def _submit_zhipin_page(url: str, message: str) -> None:
    from app.collectors.zhipin_cdp import CDP, get_debug_port

    port = get_debug_port()
    if port is None:
        raise UserInterventionRequired(
            "未检测到已登录的调试 Chrome，请先在岗位库启动调试 Chrome 并登录 BOSS 直聘。"
        )
    cdp = await CDP.connect(port)
    target_id, sid = await cdp.create_page()
    keep_open = False
    try:
        await cdp.send("Page.enable", {}, sid)
        await cdp.send("Page.navigate", {"url": url}, sid)
        ready = await cdp.wait_eval(
            "document.querySelector('.job-primary, .job-detail-box, .job-banner') ? true : false",
            sid, timeout=12, interval=0.3,
        )
        if not ready:
            raise ApplicationAgentError("岗位详情页未加载完成，请检查岗位链接或登录状态。")
        raw = await cdp.eval_js(_page_script(), sid)
        try:
            state = json.loads(raw or "{}")
        except json.JSONDecodeError as exc:
            raise ApplicationAgentError("浏览器返回了无法识别的页面状态。") from exc
        if state.get("state") == "WAITING_USER":
            raise UserInterventionRequired(state.get("reason") or "请处理浏览器中的人工验证")
        if state.get("state") == "NO_ACTION":
            raise ApplicationAgentError(state.get("reason") or "未找到自动投递入口")
        await asyncio.sleep(1.2)
        raw = await cdp.eval_js(_message_script(message), sid)
        try:
            result = json.loads(raw or "{}")
        except json.JSONDecodeError as exc:
            raise ApplicationAgentError("沟通窗口返回了无法识别的状态。") from exc
        if result.get("state") == "WAITING_USER":
            raise UserInterventionRequired(result.get("reason") or "请人工确认沟通内容")
        if result.get("state") != "SUBMITTED":
            raise ApplicationAgentError("未确认消息已发送，请到浏览器检查。")

        # BOSS 首条沟通不会自动附带简历，发送消息后必须再走一次站内简历入口。
        await asyncio.sleep(0.7)
        raw = await cdp.eval_js(_zhipin_resume_script(), sid)
        try:
            resume_result = json.loads(raw or "{}")
        except json.JSONDecodeError as exc:
            raise ApplicationAgentError("BOSS 简历发送状态无法识别。") from exc
        if resume_result.get("state") == "WAITING_USER":
            raise UserInterventionRequired(resume_result.get("reason") or "请在 BOSS 会话窗口发送简历")
        if resume_result.get("state") == "RESUME_SENT":
            return
        if resume_result.get("state") != "RESUME_CLICKED":
            raise ApplicationAgentError("未找到 BOSS 的发送简历入口，请到浏览器检查。")

        await asyncio.sleep(0.7)
        raw = await cdp.eval_js(_zhipin_resume_confirm_script(), sid)
        try:
            resume_result = json.loads(raw or "{}")
        except json.JSONDecodeError as exc:
            raise ApplicationAgentError("BOSS 简历确认状态无法识别。") from exc
        if resume_result.get("state") == "RESUME_CONFIRM_CLICKED":
            await asyncio.sleep(0.7)
            raw = await cdp.eval_js(_zhipin_resume_confirm_script(), sid)
            try:
                resume_result = json.loads(raw or "{}")
            except json.JSONDecodeError as exc:
                raise ApplicationAgentError("BOSS 简历发送结果无法识别。") from exc
        if resume_result.get("state") == "WAITING_USER":
            raise UserInterventionRequired(resume_result.get("reason") or "请在 BOSS 会话窗口完成简历发送")
        if resume_result.get("state") != "RESUME_SENT":
            raise ApplicationAgentError("未确认 BOSS 简历已发送，请到浏览器检查。")
    except UserInterventionRequired:
        # 留下页面给用户处理验证码/登录；只关闭 CDP 连接，不关闭浏览器标签。
        keep_open = True
        raise
    finally:
        if keep_open:
            try:
                await cdp.ws.close()
            except Exception:
                pass
        else:
            await cdp.close_page(target_id)


def _zhaopin_page_script() -> str:
    """探测智联详情页并只点击明确的首个“立即投递”入口。"""
    return r"""
(() => {
  const text = (el) => (el?.innerText || el?.textContent || '').replace(/\s+/g, ' ').trim();
  const visible = (el) => !!el && !!(el.offsetWidth || el.offsetHeight || el.getClientRects().length);
  const body = text(document.body);
  const captcha = ['.geetest_panel', '.geetest_holder', '.verify-wrap', '.security-auth',
    '.slide-verify', '[class*="captcha"]', '[class*="geetest"]']
    .some((s) => visible(document.querySelector(s))) || /滑动验证|安全验证|图形验证码/.test(body);
  if (captcha) return JSON.stringify({state: 'WAITING_USER', reason: '智联招聘需要验证码或安全验证'});

  const login = ['.header-nav__c-no-login', '.login-before.register__seo',
    '.zppp-panel-login-normal', '.zppp-container-login']
    .some((s) => visible(document.querySelector(s)));
  if (login) return JSON.stringify({state: 'WAITING_USER', reason: '请先在调试浏览器登录智联招聘'});
  const actions = Array.from(document.querySelectorAll(
    'button,a,[role="button"],[class*="btn"],[class*="apply"],[class*="投递"]'
  )).filter(visible);
  const applied = actions.find((el) => /^(已投递|投递成功)$/.test(text(el)));
  if (applied) return JSON.stringify({state: 'SUBMITTED', reason: '该岗位在智联招聘已投递'});
  if (/职位已关闭|停止招聘|职位已下线|职位已失效|暂停招聘/.test(body))
    return JSON.stringify({state: 'NO_ACTION', reason: '智联招聘岗位已关闭或停止招聘'});

  const action = actions.find((el) => /^(立即投递|投递职位|申请职位)$/.test(text(el))
    && !el.disabled && el.getAttribute('aria-disabled') !== 'true');
  if (!action) return JSON.stringify({state: 'PENDING'});
  const rect = action.getBoundingClientRect();
  return JSON.stringify({
    state: 'CLICKED',
    click: {x: rect.left + rect.width / 2, y: rect.top + rect.height / 2},
  });
})()
"""


def _zhipin_resume_script() -> str:
    """在 BOSS 会话窗口中发送账号的站内简历。"""
    return r"""
(() => {
  const text = (el) => (el?.innerText || el?.textContent || '').replace(/\s+/g, ' ').trim();
  const visible = (el) => !!el && !!(el.offsetWidth || el.offsetHeight || el.getClientRects().length);
  const body = text(document.body);
  if (/简历已发送|已发送简历|简历发送成功|附件已发送/.test(body))
    return JSON.stringify({state: 'RESUME_SENT'});
  const containers = Array.from(document.querySelectorAll(
    '.dialog-container,[role="dialog"],[class*="dialog"],[class*="chat"],[class*="conversation"]'
  )).filter(visible);
  const root = containers[containers.length - 1] || document;
  const action = Array.from(root.querySelectorAll('button,a,[role="button"],[class*="btn"]'))
    .filter(visible)
    .find((el) => {
      const value = text(el);
      return /发送简历|发简历|投递简历|附件简历|在线简历/.test(value)
        && !/查看简历|我的简历|简历管理/.test(value)
        && !el.disabled && el.getAttribute('aria-disabled') !== 'true';
    });
  if (!action) return JSON.stringify({state: 'WAITING_USER', reason: '沟通已发送，请在 BOSS 会话窗口点击“发简历”'});
  action.click();
  return JSON.stringify({state: 'RESUME_CLICKED'});
})()
"""


def _zhipin_resume_confirm_script() -> str:
    """确认 BOSS 点击发送简历后的弹层或提示。"""
    return r"""
(() => {
  const text = (el) => (el?.innerText || el?.textContent || '').replace(/\s+/g, ' ').trim();
  const visible = (el) => !!el && !!(el.offsetWidth || el.offsetHeight || el.getClientRects().length);
  const body = text(document.body);
  if (/简历已发送|已发送简历|简历发送成功|附件已发送/.test(body))
    return JSON.stringify({state: 'RESUME_SENT'});
  const captcha = ['.geetest_panel', '.geetest_holder', '.verify-wrap', '.security-auth', '.slide-verify']
    .some((s) => visible(document.querySelector(s))) || /滑动验证|安全验证|图形验证码/.test(body);
  if (captcha) return JSON.stringify({state: 'WAITING_USER', reason: '发送简历前需要完成安全验证'});
  const containers = Array.from(document.querySelectorAll(
    '.dialog-container,[role="dialog"],[class*="dialog"],[class*="popup"],[class*="layer"]'
  )).filter(visible);
  const root = containers[containers.length - 1] || document;
  const confirm = Array.from(root.querySelectorAll('button,a,[role="button"]'))
    .filter(visible)
    .find((el) => /^(发送简历|发简历|投递简历|确认发送|确认|发送)$/.test(text(el))
      && !el.disabled && el.getAttribute('aria-disabled') !== 'true');
  if (confirm) {
    confirm.click();
    return JSON.stringify({state: 'RESUME_CONFIRM_CLICKED'});
  }
  return JSON.stringify({state: 'WAITING_USER', reason: '请在 BOSS 会话窗口确认发送站内简历'});
})()
"""


def _zhaopin_result_script() -> str:
    """检查首次点击后的状态；仅在站内简历已明确选中时确认投递。"""
    return r"""
(() => {
  const text = (el) => (el?.innerText || el?.textContent || '').replace(/\s+/g, ' ').trim();
  const visible = (el) => !!el && !!(el.offsetWidth || el.offsetHeight || el.getClientRects().length);
  const body = text(document.body);
  const captcha = ['.geetest_panel', '.geetest_holder', '.verify-wrap', '.security-auth',
    '.slide-verify', '[class*="captcha"]', '[class*="geetest"]']
    .some((s) => visible(document.querySelector(s))) || /滑动验证|安全验证|图形验证码/.test(body);
  if (captcha) return JSON.stringify({state: 'WAITING_USER', reason: '智联招聘需要验证码或安全验证'});

  const login = ['.header-nav__c-no-login', '.login-before.register__seo',
    '.zppp-panel-login-normal', '.zppp-container-login']
    .some((s) => visible(document.querySelector(s)));
  if (login) return JSON.stringify({state: 'WAITING_USER', reason: '请先在调试浏览器登录智联招聘'});

  const appPrompt = Array.from(document.querySelectorAll(
    '[role="dialog"],[class*="modal"],[class*="dialog"],[class*="popup"],[class*="layer"]'
  )).filter(visible).map(text).join(' ');
  if (/下载智联APP|下载APP|请使用APP|扫码投递|二维码/.test(appPrompt))
    return JSON.stringify({state: 'WAITING_USER', reason: '智联网页端提示需要使用 APP 或扫码投递，当前页面无法继续自动提交'});

  const actions = Array.from(document.querySelectorAll(
    'button,a,[role="button"],[class*="btn"],[class*="apply"],[class*="投递"]'
  )).filter(visible);
  if (actions.some((el) => /^(已投递|投递成功)$/.test(text(el))))
    return JSON.stringify({state: 'SUBMITTED'});
  const notices = Array.from(document.querySelectorAll(
    '[class*="toast"],[class*="message"],[class*="notification"],[role="alert"]'
  )).filter(visible).map(text).join(' ');
  if (/投递成功|简历已投递|已成功投递/.test(notices))
    return JSON.stringify({state: 'SUBMITTED'});

  const containers = Array.from(document.querySelectorAll(
    '[role="dialog"],[class*="modal"],[class*="dialog"],[class*="popup"],[class*="popper"],[class*="layer"],[class*="resume"]'
  )).filter(visible);
  const resumeContainer = containers.find((el) => /简历|投递/.test(text(el)));
  if (resumeContainer) {
    const resumeText = text(resumeContainer);
    if (/请先创建简历|暂无简历|完善简历|简历完整度|补充求职信息|简历未完善/.test(resumeText))
      return JSON.stringify({state: 'WAITING_USER', reason: '请先在智联招聘完善在线简历'});
    const choices = Array.from(resumeContainer.querySelectorAll(
      'input[type="radio"],input[type="checkbox"],[role="radio"],[role="checkbox"]'
    )).filter(visible);
    const selected = choices.filter((el) => el.checked || el.getAttribute('aria-checked') === 'true');
    if (choices.length > 1 && !selected.length)
      return JSON.stringify({state: 'WAITING_USER', reason: '请在智联招聘选择要使用的站内简历'});
    const confirm = Array.from(resumeContainer.querySelectorAll(
      'button,a,[role="button"],[class*="btn"],[class*="apply"],[class*="投递"]'
    ))
      .filter(visible)
      .find((el) => /^(投递简历|确认投递|立即投递|提交简历|发送简历|确认|确定)$/.test(text(el)) && !el.disabled
        && el.getAttribute('aria-disabled') !== 'true');
    if (confirm) {
      const rect = confirm.getBoundingClientRect();
      return JSON.stringify({
        state: 'CONFIRM_CLICKED',
        click: {x: rect.left + rect.width / 2, y: rect.top + rect.height / 2},
      });
    }
    return JSON.stringify({state: 'WAITING_USER', reason: '请在智联招聘确认站内简历并完成投递'});
  }
  return JSON.stringify({state: 'PENDING'});
})()
"""


async def _poll_zhaopin_result(cdp, sid, *, timeout: float = 12.0) -> dict:
    """轮询智联投递结果，给前端渲染和弹层打开留出时间。"""
    deadline = asyncio.get_running_loop().time() + timeout
    confirm_clicked = False
    while asyncio.get_running_loop().time() < deadline:
        raw = await cdp.eval_js(_zhaopin_result_script(), sid)
        try:
            result = json.loads(raw or "{}")
        except json.JSONDecodeError as exc:
            raise ApplicationAgentError("智联投递结果无法识别。") from exc
        state = result.get("state") or "PENDING"
        if state == "SUBMITTED":
            return result
        if state == "WAITING_USER":
            raise UserInterventionRequired(result.get("reason") or "请在智联招聘完成投递确认")
        if state == "CONFIRM_CLICKED":
            if not confirm_clicked:
                await _trusted_cdp_click(cdp, sid, result.get("click"))
                confirm_clicked = True
        await asyncio.sleep(0.5)

    if confirm_clicked:
        raise UserInterventionRequired("智联已点击确认投递，但页面未返回成功状态，请在浏览器核对投递结果")
    raise UserInterventionRequired(
        "智联职位详情已打开，但未出现投递结果或简历确认窗口，请在浏览器中检查“立即投递”按钮"
    )


async def _poll_zhaopin_entry(cdp, sid, *, timeout: float = 15.0) -> dict:
    """等待智联详情页完成渲染并出现投递入口。"""
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        raw = await cdp.eval_js(_zhaopin_page_script(), sid)
        try:
            state = json.loads(raw or "{}")
        except json.JSONDecodeError as exc:
            raise ApplicationAgentError("智联页面返回了无法识别的状态。") from exc
        name = state.get("state") or "PENDING"
        if name == "CLICKED":
            await _trusted_cdp_click(cdp, sid, state.get("click"))
            return state
        if name == "SUBMITTED":
            return state
        if name == "WAITING_USER":
            raise UserInterventionRequired(state.get("reason") or "请处理智联招聘页面")
        if name == "NO_ACTION":
            raise ApplicationAgentError(state.get("reason") or "智联岗位当前不可投递")
        await asyncio.sleep(0.5)
    raise UserInterventionRequired(
        "智联职位详情已打开，但未检测到“立即投递”入口；请确认已登录并检查页面后再继续"
    )


async def _trusted_cdp_click(cdp, sid, point: dict | None) -> None:
    """用 CDP 鼠标事件触发平台按钮，避免页面忽略 HTMLElement.click()。"""
    if not point:
        # 模拟 CDP 在单元测试中不提供坐标；真实页面必须返回坐标。
        return
    try:
        x = float(point["x"])
        y = float(point["y"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ApplicationAgentError("智联投递按钮坐标无效，请在浏览器中手动检查。") from exc
    await cdp.send("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y}, sid)
    await cdp.send(
        "Input.dispatchMouseEvent",
        {"type": "mousePressed", "x": x, "y": y, "button": "left", "clickCount": 1},
        sid,
    )
    await cdp.send(
        "Input.dispatchMouseEvent",
        {"type": "mouseReleased", "x": x, "y": y, "button": "left", "clickCount": 1},
        sid,
    )


async def _submit_zhaopin_page(url: str) -> None:
    """使用同一调试 Chrome 的智联登录会话投递站内在线简历。"""
    from app.collectors.zhipin_cdp import CDP, get_debug_port

    port = get_debug_port()
    if port is None:
        raise UserInterventionRequired(
            "未检测到调试 Chrome，请先在岗位库启动浏览器并登录智联招聘。"
        )
    cdp = await CDP.connect(port)
    target_id, sid = await cdp.create_page()
    keep_open = False
    try:
        await cdp.send("Page.enable", {}, sid)
        await cdp.send("Page.navigate", {"url": url}, sid)
        ready = await cdp.wait_eval(
            "document.body && document.body.innerText && document.body.innerText.length > 100",
            sid,
            timeout=20,
            interval=0.3,
        )
        if not ready:
            raise ApplicationAgentError("智联岗位详情页未加载完成，请检查岗位链接或网络状态。")
        state = await _poll_zhaopin_entry(cdp, sid)
        if state.get("state") == "SUBMITTED":
            return

        await _poll_zhaopin_result(cdp, sid)
    except UserInterventionRequired:
        keep_open = True
        raise
    finally:
        if keep_open:
            try:
                await cdp.ws.close()
            except Exception:
                pass
        else:
            await cdp.close_page(target_id)


def _run_async(coro) -> None:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        asyncio.run(coro)
        return
    import concurrent.futures

    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        pool.submit(lambda: asyncio.run(coro)).result()


def submit_platform_application(
    application_id: int,
    task_id: int,
    message: str | None = None,
) -> None:
    """后台执行平台自动投递，独立创建数据库会话。"""
    from app.core.database import SessionLocal
    from app.models.profile import CandidateProfile

    db = SessionLocal()
    try:
        task = agent_service.get_task(db, task_id)
        app = db.get(Application, application_id)
        if task is None or app is None:
            if task:
                agent_service.set_status(db, task, "FAILED", error="自动投递记录不存在")
            return
        job = db.get(Job, app.job_id)
        if job is None or not platform_apply_supported(job.source):
            agent_service.set_status(db, task, "FAILED", error="当前岗位平台不支持自动投递")
            return
        if not job.source_url:
            agent_service.set_status(db, task, "FAILED", error="岗位缺少原始链接，无法自动投递")
            return
        label = platform_name(job.source)
        agent_service.set_status(
            db, task, "RUNNING", progress=10, message=f"打开已登录的{label}页面"
        )
        if app.status in ("PENDING", "FAILED", "WAITING_USER"):
            application_service.transition(
                db, app, "SUBMITTING", operator="AGENT", comment=f"开始{label}自动投递"
            )
        app.waiting_reason = None
        app.error_message = None
        profile = (
            db.query(CandidateProfile)
            .filter(CandidateProfile.user_id == app.user_id, CandidateProfile.is_current.is_(True))
            .first()
        )
        contact_message = None
        if platform_sends_contact_message(job.source):
            contact_message = (message or "").strip()[:500] or build_contact_message(app, job, profile)
        app.channel = "PLATFORM"
        app.platform = job.source
        app.note = f"{label}自动投递执行中"
        db.commit()
        try:
            if job.source == "zhipin":
                _run_async(_submit_zhipin_page(job.source_url, contact_message or ""))
            elif job.source == "zhaopin":
                _run_async(_submit_zhaopin_page(job.source_url))
            else:  # 上面的平台白名单应保证不会进入此分支
                raise ApplicationAgentError("当前岗位平台不支持自动投递")
        except UserInterventionRequired as exc:
            db.rollback()
            app = db.get(Application, application_id)
            reason = str(exc)[:500]
            if app and app.status == "SUBMITTING":
                application_service.transition(
                    db,
                    app,
                    "WAITING_USER",
                    operator="AGENT",
                    comment=f"等待人工处理：{reason[:300]}",
                )
                app.waiting_reason = reason
                app.note = f"等待人工接管：{reason[:450]}"
                db.commit()
            task = agent_service.get_task(db, task_id)
            if task:
                agent_service.set_status(
                    db, task, "WAITING_USER", progress=35,
                    message=reason,
                )
            return
        except Exception as exc:  # noqa: BLE001
            logger.exception("平台自动投递失败 application_id=%s", application_id)
            db.rollback()
            app = db.get(Application, application_id)
            if app and app.status == "SUBMITTING":
                error_text = str(exc)[:500]
                app.error_message = error_text
                application_service.transition(
                    db, app, "FAILED", operator="AGENT", comment=f"自动投递失败：{error_text[:300]}"
                )
            task = agent_service.get_task(db, task_id)
            if task:
                agent_service.set_status(db, task, "FAILED", progress=100, error=str(exc)[:500])
            return

        app = db.get(Application, application_id)
        app.sent_at = datetime.now()
        app.waiting_reason = None
        app.error_message = None
        app.note = "BOSS 已发送沟通消息和站内简历" if job.source == "zhipin" else "智联招聘已投递在线简历"
        application_service.transition(
            db,
            app,
            "SUBMITTED",
            operator="AGENT",
            comment=("BOSS 自动沟通消息和站内简历已发送" if job.source == "zhipin" else "智联招聘在线简历已投递"),
        )
        task = agent_service.get_task(db, task_id)
        if task:
            agent_service.set_status(
                db, task, "SUCCESS", progress=100, message=f"{label}自动投递完成"
            )
    except Exception as exc:  # noqa: BLE001
        logger.exception("自动投递任务异常 application_id=%s", application_id)
        db.rollback()
        task = agent_service.get_task(db, task_id)
        if task:
            agent_service.set_status(db, task, "FAILED", error=str(exc)[:500])
    finally:
        db.close()
