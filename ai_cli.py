import importlib.util
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import threading
import unicodedata
from pathlib import Path

AGENTS = ("dsh", "codex", "opencode", "claude", "gemini", "aider")
ROWS = 3
PREFIX = "│ "
PREFIX_WIDTH = 2
VENDOR_DIR = Path.home() / ".local" / "share" / "ai" / "vendor"
if VENDOR_DIR.is_dir() and str(VENDOR_DIR) not in sys.path:
    sys.path.insert(0, str(VENDOR_DIR))


def fail(message, code=1):
    print(message, file=sys.stderr)
    raise SystemExit(code)


def config_dir():
    override = os.environ.get("AI_CONFIG_DIR")
    if override:
        return Path(override)
    if os.name == "nt":
        appdata = os.environ.get("APPDATA")
        if appdata:
            return Path(appdata) / "ai"
        return Path.home() / ".config" / "ai"
    xdg = os.environ.get("XDG_CONFIG_HOME")
    if xdg:
        return Path(xdg) / "ai"
    return Path.home() / ".config" / "ai"


def cache_dir():
    override = os.environ.get("AI_CACHE_DIR")
    if override:
        return Path(override)
    if os.name == "nt":
        local = os.environ.get("LOCALAPPDATA")
        if local:
            return Path(local) / "ai" / "cache"
        return Path.home() / ".cache" / "ai"
    xdg = os.environ.get("XDG_CACHE_HOME")
    if xdg:
        return Path(xdg) / "ai"
    return Path.home() / ".cache" / "ai"


def config_file():
    return config_dir() / "agent"


def saved_default():
    path = config_file()
    if not path.is_file():
        return None
    value = path.read_text(encoding="utf-8").strip()
    return value or None


def default_agent():
    agent, source = configured_default()
    if agent:
        return agent, source
    ready = ready_agents()
    if len(ready) == 1:
        return ready[0], "自动检测（唯一就绪）"
    if ready:
        fail(
            "ai: 未设置默认 agent；就绪的 agent: "
            + "、".join(ready)
            + "。运行 ai use <agent> 选择。"
        )
    fail("ai: 未检测到就绪的 agent。运行 ai doctor 查看配置。")


def find_dsh():
    override = os.environ.get("DSH_BIN")
    if override:
        path = Path(override)
        if path.is_file() and os.access(path, os.X_OK):
            return str(path)
        return None
    found = shutil.which("dsh")
    if found:
        return found
    if sys.platform == "darwin":
        candidate = Path("/Applications/DeepSeek Harness.app/Contents/Resources/runtime/cli/bin/dsh")
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return None


def find_agent(agent):
    if agent == "dsh":
        return find_dsh()
    return shutil.which(agent)


def require_agent(agent):
    path = find_agent(agent)
    if path:
        return path
    if agent == "dsh":
        fail("ai: 找不到可执行的 dsh，请安装 DeepSeek Harness 或设置 DSH_BIN")
    fail(f"ai: 未安装 {agent}")


def codex_skip_git():
    git = shutil.which("git")
    if not git:
        return True
    result = subprocess.run(
        [git, "rev-parse", "--is-inside-work-tree"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return result.returncode != 0


def build_command(agent, args):
    path = require_agent(agent)
    if agent == "dsh":
        command = [path, "headless", *dsh_model_args()]
    elif agent == "codex":
        command = [path, "exec"]
        if codex_skip_git():
            command.append("--skip-git-repo-check")
        command += configured_model_args(agent, args)
    elif agent == "opencode":
        command = [path, "run", *configured_model_args(agent, args)]
    elif agent == "claude":
        command = [path, *configured_model_args(agent, args), "-p"]
    elif agent == "gemini":
        command = [path, *configured_model_args(agent, args), "-p"]
    else:
        command = [path, *configured_model_args(agent, args), "--message"]
    return command + list(args)


def usage():
    print(
        """用法:
  ai 任务                使用默认 agent，普通任务文字可不加引号
  ai <agent> "任务"      指定 agent: dsh codex opencode claude gemini aider
  ai -a <agent> "任务"   同上，显式指定
  ai use [agent]         切换默认 agent；不带参数查看当前默认
  ai model [agent]       从已配置的模型中选择；默认使用当前 agent
  ai model [agent] --list   查看已配置的模型
  ai model [agent] --reset  清除 ai 保存的模型，恢复使用 agent 自身配置
  ai --list              列出支持的 agent、就绪状态与安装情况
  ai doctor [agent]      检查 agent、profile、模型与凭据配置
  ai install             安装当前脚本并配置 zsh/bash/PowerShell/CMD 入口
                         交互运行时会扫描模型配置并提示选择默认 agent 和模型
环境变量 AI_AGENT 可临时覆盖默认 agent，AI_AGENT_ARGS 可附加自然语言入口传给当前 agent 的选项，
DSH_BIN 可指定 dsh 启动器路径。""",
        file=sys.stderr,
    )


def agent_list():
    agent, source = display_default()
    if agent:
        print(f"当前默认 agent: {agent}（{source}）")
        selection = load_model_selections().get(agent)
        if selection:
            print(f"当前默认模型: {format_model_selection(selection)}")
    else:
        print("当前默认 agent: 未设置")
    for name in AGENTS:
        info = agent_readiness(name)
        marker = "*" if name == agent else " "
        line = f"{marker} {name:<9} {readiness_label(info['status'])}"
        if info.get("path"):
            line += f"  {info['path']}"
        print(line)
        if info["status"] != "ready" and info.get("issues"):
            print(f"    {info['issues'][0]}")


def agent_use(args):
    if not args:
        agent, source = configured_default()
        if not agent:
            ready = ready_agents()
            if len(ready) == 1:
                agent, source = ready[0], "自动检测（唯一就绪）"
            else:
                print("当前默认 agent: 未设置")
                if ready:
                    print("就绪的 agent: " + "、".join(ready))
                print("运行 ai use <agent> 选择。")
                return 0
        print(f"当前默认 agent: {agent}（{source}）")
        saved = saved_default()
        if saved and saved != agent:
            print(f"已保存的默认 agent: {saved}（被 {source} 覆盖）")
        selection = load_model_selections().get(agent)
        print(f"当前模型: {format_model_selection(selection) or '使用 agent 自身配置'}")
        info = agent_readiness(agent)
        print(f"当前状态: {readiness_label(info['status'])}")
        for issue in info["issues"]:
            print(f"问题: {issue}")
        return 0
    if len(args) != 1:
        usage()
        return 2
    agent = args[0]
    if agent not in AGENTS:
        fail(f"ai: 不支持的 agent '{agent}'（支持 {' '.join(AGENTS)}）", 2)
    path = config_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(agent + "\n", encoding="utf-8")
    print(f"默认 agent 已切换为: {agent}（写入 {path}）")
    selection = load_model_selections().get(agent)
    print(f"当前模型: {format_model_selection(selection) or '使用 agent 自身配置'}")
    info = agent_readiness(agent)
    print(f"当前状态: {readiness_label(info['status'])}")
    for issue in info["issues"]:
        print(f"注意: {issue}", file=sys.stderr)
    env = os.environ.get("AI_AGENT")
    if env:
        print(f"注意: 环境变量 AI_AGENT={env} 会覆盖该默认值", file=sys.stderr)
    return 0


def models_file():
    return config_dir() / "models.json"


def load_model_selections():
    path = models_file()
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def format_model_selection(selection):
    if not selection:
        return ""
    provider = selection.get("provider")
    model = selection.get("model") or ""
    if provider:
        return f"{provider} / {model}"
    return model


def write_dsh_patch(selection):
    path = config_dir() / "dsh-model.patch.yml"
    if selection:
        provider = selection.get("provider")
        model = selection.get("model")
        if not provider or not model:
            fail("ai: DSH 模型配置缺少 provider 或 model", 2)
        content = (
            "- id: agent-default-model\n"
            "  config:\n"
            f"    provider: {json.dumps(provider)}\n"
            f"    model: {json.dumps(model)}\n"
        )
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    elif path.is_file():
        path.unlink()


def save_model_selection(agent, selection):
    path = models_file()
    data = load_model_selections()
    if selection:
        data[agent] = selection
    else:
        data.pop(agent, None)
    if data:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    elif path.is_file():
        path.unlink()
    if agent == "dsh":
        write_dsh_patch(selection)


def has_model_option(args):
    for arg in args:
        if arg in ("-m", "--model") or arg.startswith("--model="):
            return True
    return False


def configured_model_args(agent, user_args):
    if has_model_option(user_args):
        return []
    selection = load_model_selections().get(agent)
    if not selection or not selection.get("model"):
        return []
    flag = "-m" if agent in ("codex", "opencode") else "--model"
    return [flag, selection["model"]]


def dsh_model_args():
    selection = load_model_selections().get("dsh")
    if not selection:
        return []
    write_dsh_patch(selection)
    return ["--patch", str(config_dir() / "dsh-model.patch.yml")]


def ensure_vendor_package(module_name, distribution, purpose, fail_on_error=False):
    if importlib.util.find_spec(module_name) is not None:
        return
    VENDOR_DIR.mkdir(parents=True, exist_ok=True)
    print(f"正在准备 {distribution}：{VENDOR_DIR}", flush=True)
    result = subprocess.run(
        [sys.executable, "-m", "pip", "install", "--target", str(VENDOR_DIR), distribution]
    )
    if result.returncode != 0:
        message = f"安装 {distribution} 失败"
        if fail_on_error:
            fail(f"ai: {message}，无法{purpose}")
        raise ValueError(message)
    if str(VENDOR_DIR) not in sys.path:
        sys.path.insert(0, str(VENDOR_DIR))
    importlib.invalidate_caches()
    if importlib.util.find_spec(module_name) is None:
        message = f"安装 {distribution} 后仍无法导入"
        if fail_on_error:
            fail(f"ai: {message}，无法{purpose}")
        raise ValueError(message)


def yaml_available():
    return importlib.util.find_spec("yaml") is not None


def ensure_yaml(allow_install=False):
    if yaml_available():
        return True
    if not allow_install:
        return False
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        return False
    raw = read_choice_line(
        f"读取 DSH YAML 配置需要 PyYAML。是否安装到 {VENDOR_DIR}？[y/N]: "
    )
    if raw is None or raw.lower() not in ("y", "yes"):
        return False
    ensure_vendor_package("yaml", "PyYAML", "扫描 YAML 模型配置")
    return yaml_available()


def ensure_rich():
    ensure_vendor_package("rich", "rich", "渲染 Markdown", fail_on_error=True)


def render_markdown(text):
    ensure_rich()
    from rich.console import Console
    from rich.markdown import Markdown

    enable_ansi()
    Console(file=sys.stdout, force_terminal=True).print(Markdown(text))
    sys.stdout.flush()


def load_yaml(text, allow_install=False):
    if not ensure_yaml(allow_install):
        raise ValueError("缺少 PyYAML")
    import yaml

    class Loader(yaml.SafeLoader):
        pass

    Loader.add_multi_constructor(
        "tag:yaml.org,2002:js",
        lambda loader, suffix, node: loader.construct_scalar(node),
    )
    try:
        return yaml.load(text, Loader=Loader)
    except yaml.YAMLError:
        raise ValueError("YAML 格式无效") from None


def collect_provider_configs(node, providers):
    if isinstance(node, dict):
        current = node.get("providers")
        if isinstance(current, dict):
            for name, config in current.items():
                if isinstance(config, dict):
                    providers.setdefault(name, config)
        for value in node.values():
            collect_provider_configs(value, providers)
    elif isinstance(node, list):
        for value in node:
            collect_provider_configs(value, providers)


def find_agent_default_model(node):
    if isinstance(node, dict):
        if node.get("id") == "agent-default-model":
            config = node.get("config")
            if isinstance(config, dict) and config.get("provider") and config.get("model"):
                return config["provider"], config["model"]
        for value in node.values():
            result = find_agent_default_model(value)
            if result:
                return result
    elif isinstance(node, list):
        for value in node:
            result = find_agent_default_model(value)
            if result:
                return result
    return None


DSH_DEFAULT_PROVIDER = "deepseek-official"
DSH_DEFAULT_MODEL = "deepseek-flash"


def dsh_home_dir():
    return Path(os.environ.get("DSH_HOME") or (Path.home() / ".dsh"))


def dsh_profile_dir():
    return dsh_home_dir() / "profiles" / "headless"


def load_dsh_config(allow_install=False):
    dsh_home = dsh_home_dir()
    providers = {}
    profile_default = None
    for source in (
        dsh_profile_dir() / "cordis.patch.yml",
        dsh_profile_dir() / "cordis.yml",
        dsh_home / "settings.yaml",
    ):
        if not source.is_file():
            continue
        data = load_yaml(source.read_text(encoding="utf-8"), allow_install=allow_install)
        collect_provider_configs(data, providers)
        if profile_default is None:
            found = find_agent_default_model(data)
            if found:
                profile_default = found
    return providers, profile_default


def dsh_active_model(providers, profile_default):
    saved = load_model_selections().get("dsh") or {}
    if saved.get("provider") and saved.get("model"):
        return saved.get("provider"), saved.get("model")
    if profile_default:
        return profile_default
    return DSH_DEFAULT_PROVIDER, DSH_DEFAULT_MODEL


def dotenv_has_value(path, name):
    if not path.is_file():
        return False
    pattern = re.compile(
        r"^\s*(?:export\s+)?" + re.escape(name) + r"\s*=\s*(.*?)\s*$"
    )
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.lstrip().startswith("#"):
            continue
        match = pattern.match(line)
        if not match:
            continue
        value = match.group(1)
        if value and value not in ('""', "''"):
            return True
    return False


def credential_lookup(name, dsh_home):
    if name in os.environ:
        if os.environ[name] != "":
            return "启动环境", False
        return None, True
    for label, path in (
        ("当前目录 .env", Path.cwd() / ".env"),
        ("$DSH_HOME/.env", dsh_home / ".env"),
    ):
        if dotenv_has_value(path, name):
            return label, False
    return None, False


def scan_dsh_models():
    providers, profile_default = load_dsh_config(allow_install=True)
    # Recent Harness profiles inherit their defaults from a stack of bundles.
    launcher = find_dsh()
    if launcher:
        try:
            result = subprocess.run(
                [launcher, "headless", "--dump-config"],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                timeout=5,
            )
        except (OSError, subprocess.TimeoutExpired):
            result = None
        if result and result.returncode == 0 and result.stdout.strip():
            data = load_yaml(result.stdout, allow_install=True)
            collect_provider_configs(data, providers)
            profile_default = find_agent_default_model(data) or profile_default
    current = dsh_active_model(providers, profile_default)
    choices = []
    seen = set()
    for provider, config in providers.items():
        models = config.get("models")
        if not isinstance(models, list):
            continue
        for entry in models:
            if not isinstance(entry, dict):
                continue
            model_id = entry.get("id")
            if not model_id:
                continue
            key = (provider, model_id)
            if key in seen:
                continue
            seen.add(key)
            name = entry.get("name") or model_id
            label = f"{provider} / {name} ({model_id})"
            if key == current:
                label += "  ← 当前"
            choices.append((label, {"provider": provider, "model": model_id}))
    if current and current not in seen:
        provider, model_id = current
        choices.insert(
            0,
            (
                f"{provider} / {model_id}  ← 当前",
                {"provider": provider, "model": model_id},
            ),
        )
    return choices


def scan_codex_models():
    import tomllib

    codex_home = Path(os.environ.get("CODEX_HOME") or (Path.home() / ".codex"))
    config_path = codex_home / "config.toml"
    if not config_path.is_file():
        return []
    config = tomllib.loads(config_path.read_text(encoding="utf-8"))
    current = config.get("model")
    saved = (load_model_selections().get("codex") or {}).get("model")
    marker = saved or current
    items = []
    seen = set()

    def add(slug, name):
        if not slug or slug in seen:
            return
        seen.add(slug)
        items.append((slug, name))

    if current:
        add(current, "当前配置")
    catalog = config.get("model_catalog_json")
    if catalog:
        catalog_path = Path(catalog)
        if not catalog_path.is_absolute():
            catalog_path = codex_home / catalog_path
        if catalog_path.is_file():
            data = json.loads(catalog_path.read_text(encoding="utf-8"))
            for entry in data.get("models") or []:
                if not isinstance(entry, dict):
                    continue
                slug = entry.get("slug") or entry.get("id")
                add(slug, entry.get("display_name") or entry.get("name"))
    choices = []
    for slug, name in items:
        label = f"{name} ({slug})" if name and name != slug else slug
        if slug == marker:
            label += "  ← 当前"
        choices.append((label, {"model": slug}))
    return choices


def load_jsonc(text):
    # Match strings first so comment markers and commas inside them are preserved.
    strings = r'"(?:\\.|[^"\\])*"'
    without_comments = re.sub(
        strings + r"|//[^\r\n]*|/\*[\s\S]*?\*/",
        lambda token: token[0] if token[0].startswith('"') else " ",
        text,
    )
    without_trailing_commas = re.sub(
        strings + r"|,(?=\s*[}\]])",
        lambda token: token[0] if token[0].startswith('"') else "",
        without_comments,
    )
    return json.loads(without_trailing_commas)


def scan_opencode_models():
    config_root = Path(os.environ.get("OPENCODE_CONFIG_DIR") or (Path.home() / ".config" / "opencode"))
    models = []
    for path in (config_root / "opencode.json", config_root / "opencode.jsonc"):
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8-sig")
        data = load_jsonc(text) if path.suffix == ".jsonc" else json.loads(text)
        model = data.get("model")
        if isinstance(model, str):
            models.append(model)
        disabled = data.get("disabled_providers") or []
        for key in ("provider", "providers"):
            providers = data.get(key)
            if not isinstance(providers, dict):
                continue
            for provider_name, config in providers.items():
                if provider_name in disabled or not isinstance(config, dict):
                    continue
                provider_models = config.get("models")
                if not isinstance(provider_models, dict):
                    continue
                for model_name in provider_models:
                    models.append(f"{provider_name}/{model_name}")
    saved = (load_model_selections().get("opencode") or {}).get("model")
    return single_model_choices(models, saved)


def single_model_choices(models, saved):
    choices = []
    seen = set()
    for model in models:
        if not model or model in seen:
            continue
        seen.add(model)
        label = model
        if model == saved:
            label += "  ← 当前"
        choices.append((label, {"model": model}))
    return choices


def scan_claude_models():
    models = []
    for path in (
        Path.home() / ".claude" / "settings.json",
        Path.home() / ".claude" / "settings.local.json",
    ):
        if path.is_file():
            data = json.loads(path.read_text(encoding="utf-8"))
            model = data.get("model")
            if isinstance(model, str):
                models.append(model)
    env = os.environ.get("ANTHROPIC_MODEL")
    if env:
        models.append(env)
    saved = (load_model_selections().get("claude") or {}).get("model")
    return single_model_choices(models, saved)


def scan_gemini_models():
    models = []
    path = Path.home() / ".gemini" / "settings.json"
    if path.is_file():
        data = json.loads(path.read_text(encoding="utf-8"))
        model = data.get("model")
        if isinstance(model, str):
            models.append(model)
        elif isinstance(model, dict):
            name = model.get("name")
            if isinstance(name, str):
                models.append(name)
    saved = (load_model_selections().get("gemini") or {}).get("model")
    return single_model_choices(models, saved)


def scan_aider_models():
    models = []
    for path in (Path.home() / ".aider.conf.yml", Path.cwd() / ".aider.conf.yml"):
        if path.is_file():
            data = load_yaml(path.read_text(encoding="utf-8"), allow_install=True)
            if isinstance(data, dict):
                model = data.get("model")
                if isinstance(model, str):
                    models.append(model)
    saved = (load_model_selections().get("aider") or {}).get("model")
    return single_model_choices(models, saved)


def scan_models(agent):
    if not find_agent(agent):
        return []
    if agent == "dsh":
        return scan_dsh_models()
    if agent == "codex":
        return scan_codex_models()
    if agent == "opencode":
        return scan_opencode_models()
    if agent == "claude":
        return scan_claude_models()
    if agent == "gemini":
        return scan_gemini_models()
    if agent == "aider":
        return scan_aider_models()
    return []


def readiness_label(status):
    return {
        "ready": "就绪",
        "needs_setup": "需要配置",
        "missing": "未安装",
        "unknown": "未验证",
    }.get(status, status)


def dsh_readiness_info():
    path = find_dsh()
    info = {
        "agent": "dsh",
        "status": "missing",
        "path": path,
        "issues": [],
        "notes": [],
    }
    if not path:
        return info
    dsh_home = dsh_home_dir()
    if not dsh_profile_dir().is_dir():
        info["notes"].append("headless profile 尚未初始化；首次运行会由 DSH 自动创建")
    if not yaml_available():
        info["status"] = "unknown"
        info["notes"].append("缺少 PyYAML，无法读取 DSH provider/model 配置")
        return info
    try:
        providers, profile_default = load_dsh_config(allow_install=False)
    except ValueError as error:
        info["status"] = "needs_setup"
        info["issues"].append(f"无法读取 DSH 配置: {error}")
        return info
    provider, model_id = dsh_active_model(providers, profile_default)
    info["model"] = f"{provider} / {model_id}"
    info["provider"] = provider
    info["model_id"] = model_id
    provider_config = providers.get(provider)
    env_name = None
    if provider_config is not None:
        env_name = provider_config.get("apiKeyEnv")
    elif provider == DSH_DEFAULT_PROVIDER:
        env_name = "DEEPSEEK_API_KEY"
    else:
        info["issues"].append(f"未找到 provider '{provider}' 的配置")
    if env_name:
        info["credential_env"] = env_name
        source, shadowed = credential_lookup(env_name, dsh_home)
        if shadowed:
            info["issues"].append(f"{env_name} 在启动环境中为空，会屏蔽 .env")
        elif source:
            info["credential_source"] = source
            info["notes"].append(f"凭据 {env_name} 来自 {source}")
        else:
            info["issues"].append(
                f"缺少 {env_name}（启动环境、当前目录 .env、{dsh_home}/.env 均未提供）"
            )
    elif provider_config is not None:
        info["notes"].append(
            "该 provider 未声明 apiKeyEnv；headless 凭据需由 DSH 配置或存储凭据补丁提供，无法离线确认"
        )
    mode = os.environ.get("DSH_PERMISSION_MODE") or "DSH 配置默认"
    info["permission_mode"] = mode
    info["notes"].append(f"权限模式: {mode}；headless 没有交互审批通道")
    info["status"] = "needs_setup" if info["issues"] else "ready"
    return info


def agent_readiness(agent):
    if agent == "dsh":
        return dsh_readiness_info()
    path = find_agent(agent)
    if not path:
        return {
            "agent": agent,
            "status": "missing",
            "path": None,
            "issues": [],
            "notes": [],
        }
    return {
        "agent": agent,
        "status": "ready",
        "path": path,
        "issues": [],
        "notes": ["凭据由 agent 自身管理，doctor 不验证登录状态"],
    }


def ready_agents():
    return [name for name in AGENTS if agent_readiness(name)["status"] == "ready"]


def configured_default():
    env = os.environ.get("AI_AGENT")
    if env:
        agent = env.strip()
        if agent not in AGENTS:
            fail(
                f"ai: 不认识的 agent '{agent}'（支持 {' '.join(AGENTS)}），来源: 环境变量 AI_AGENT"
            )
        return agent, "环境变量 AI_AGENT"
    saved = saved_default()
    if saved:
        if saved not in AGENTS:
            fail(
                f"ai: 不认识的 agent '{saved}'（支持 {' '.join(AGENTS)}），来源: {config_file()}"
            )
        return saved, str(config_file())
    return None, None


def display_default():
    agent, source = configured_default()
    if agent:
        return agent, source
    ready = ready_agents()
    if len(ready) == 1:
        return ready[0], "自动检测（唯一就绪）"
    return None, None


def auto_select_default():
    agent, _ = configured_default()
    if agent:
        info = agent_readiness(agent)
        if info["status"] != "ready":
            print(
                f"当前默认 agent {agent} 状态: {readiness_label(info['status'])}；运行 ai doctor {agent} 查看。"
            )
        return
    ready = ready_agents()
    if len(ready) == 1:
        path = config_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(ready[0] + "\n", encoding="utf-8")
        print(f"已自动设置默认 agent: {ready[0]}（唯一就绪）")
    elif ready:
        print(
            "未设置默认 agent；就绪的 agent: "
            + "、".join(ready)
            + "。运行 ai use <agent> 选择。"
        )
    else:
        print("未设置默认 agent；未检测到就绪的 agent。运行 ai doctor 查看配置。")


def agent_doctor(args):
    if len(args) > 1:
        fail("用法: ai doctor [agent]", 2)
    if args:
        agent = args[0]
        if agent not in AGENTS:
            fail(f"ai: 不支持的 agent '{agent}'（支持 {' '.join(AGENTS)}）", 2)
        infos = [(agent, agent_readiness(agent))]
    else:
        configured, source = configured_default()
        if configured:
            print(f"当前默认 agent: {configured}（{source}）")
        else:
            shown, shown_source = display_default()
            if shown:
                print(f"当前默认 agent: {shown}（{shown_source}）")
            else:
                print("当前默认 agent: 未设置")
        infos = [(name, agent_readiness(name)) for name in AGENTS]
    for name, info in infos:
        line = f"{name}: {readiness_label(info['status'])}"
        if info.get("path"):
            line += f" — {info['path']}"
        print(line)
        if info.get("model"):
            print(f"  模型: {info['model']}")
        if info.get("credential_env"):
            if info.get("credential_source"):
                print(
                    f"  凭据: {info['credential_env']}（{info['credential_source']}）"
                )
            else:
                print(f"  凭据: 缺少 {info['credential_env']}")
        for issue in info.get("issues", []):
            print(f"  问题: {issue}")
        for note in info.get("notes", []):
            print(f"  说明: {note}")
    if args:
        return 0 if infos[0][1]["status"] == "ready" else 1
    if any(info["status"] == "ready" for _, info in infos):
        configured, _ = configured_default()
        if configured:
            return 0 if agent_readiness(configured)["status"] == "ready" else 1
        return 0
    return 1


def read_choice_line(prompt):
    print(prompt, end="", flush=True)
    line = sys.stdin.readline()
    if line == "":
        return None
    return line.strip()


KEEP = object()


def list_model_choices(agent, choices):
    print(f"\n{agent} 模型配置（{len(choices)} 个）")
    for index, (label, _) in enumerate(choices, 1):
        print(f"  {index}. {label}")


def choose_model(agent, choices):
    if len(choices) > 50:
        raw = read_choice_line(f"{agent} 可用模型 {len(choices)} 个，输入过滤关键词（回车显示全部）: ")
        if raw is None:
            return KEEP
        if raw:
            keyword = raw.lower()
            choices = [
                (label, value)
                for label, value in choices
                if keyword in label.lower()
            ]
            if not choices:
                print("没有匹配的模型。")
                return KEEP
    list_model_choices(agent, choices)
    print("  0. 清除已保存的模型选择，使用 agent 当前配置")
    while True:
        raw = read_choice_line("选择模型编号（回车保持不变）: ")
        if raw is None or raw == "":
            return KEEP
        if raw == "0":
            return None
        if raw.isdigit() and 1 <= int(raw) <= len(choices):
            return choices[int(raw) - 1][1]
        print("请输入有效编号，或直接回车。")


def model_menu(agent, *, list_only=False):
    try:
        choices = scan_models(agent)
    except (ValueError, OSError, AttributeError) as error:
        print(f"ai: 无法读取 {agent} 的模型配置（{error}）", file=sys.stderr)
        return 1
    selection = load_model_selections().get(agent)
    if selection:
        print(f"已保存的 {agent} 模型: {format_model_selection(selection)}")
    if not choices:
        print(f"未扫描到 {agent} 的模型配置。可用 ai model {agent} --reset 恢复 agent 自身配置。")
        return 0
    if list_only:
        list_model_choices(agent, choices)
        return 0
    choice = choose_model(agent, choices)
    if choice is not KEEP:
        apply_model_selection(agent, choice)
    return 0


def apply_model_selection(agent, choice):
    save_model_selection(agent, choice)
    if choice:
        print(f"已设置 {agent} 模型: {format_model_selection(choice)}")
    else:
        print(f"已恢复 {agent} 自身的模型配置")


def agent_model(args):
    positionals = [arg for arg in args if not arg.startswith("-")]
    options = [arg for arg in args if arg.startswith("-")]
    if len(positionals) > 1 or options not in ([], ["--list"], ["--reset"]):
        fail("用法: ai model [agent] [--list | --reset]", 2)
    agent = positionals[0] if positionals else default_agent()[0]
    if agent not in AGENTS:
        fail(f"ai: 不支持的 agent '{agent}'（支持 {' '.join(AGENTS)}）", 2)
    if options == ["--reset"]:
        apply_model_selection(agent, None)
        return 0
    if not find_agent(agent):
        fail(f"ai: 未检测到 {agent} 可执行文件")
    list_only = bool(options) or not (sys.stdin.isatty() and sys.stdout.isatty())
    return model_menu(agent, list_only=list_only)


def interactive_select():
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        return
    names = [name for name in AGENTS if find_agent(name)]
    if not names:
        print("未检测到已安装的 agent。安装 agent 后可用 ai use <agent> 切换。")
        return
    infos = {name: agent_readiness(name) for name in names}
    saved = saved_default()
    ready = [name for name in names if infos[name]["status"] == "ready"]
    env_agent = os.environ.get("AI_AGENT")
    if saved in names:
        preferred = saved
    elif env_agent in names:
        preferred = env_agent
    elif len(ready) == 1:
        preferred = ready[0]
    else:
        preferred = names[0]
    print("\n已安装的 agent")
    for index, name in enumerate(names, 1):
        marker = "  ← 回车选择" if name == preferred else ""
        status = readiness_label(infos[name]["status"])
        print(f"  {index}. {name}（{status}）{marker}")
    while True:
        raw = read_choice_line("选择默认 agent 编号（可直接回车）: ")
        if raw is None:
            return
        if raw == "":
            chosen = preferred
            break
        if raw.isdigit() and 1 <= int(raw) <= len(names):
            chosen = names[int(raw) - 1]
            break
        print("请输入有效编号，或直接回车。")
    if chosen != saved:
        agent_use([chosen])
    info = infos[chosen]
    if info["status"] != "ready":
        print(f"{chosen} 当前状态: {readiness_label(info['status'])}")
        for issue in info["issues"]:
            print(f"  问题: {issue}")
        for note in info["notes"]:
            print(f"  说明: {note}")
    model_menu(chosen)


def width_of(ch):
    if unicodedata.combining(ch):
        return 0
    if unicodedata.east_asian_width(ch) in ("W", "F"):
        return 2
    return 1


def clean_line(line):
    result = []
    for ch in line:
        code = ord(ch)
        if ch == "\t":
            result.append(" ")
        elif code < 32 or code == 127:
            continue
        else:
            result.append(ch)
    return "".join(result)


def wrap_line(line, limit):
    if not line:
        yield ""
        return
    segment = []
    used = 0
    for ch in line:
        w = width_of(ch)
        if used + w > limit:
            yield "".join(segment)
            segment = []
            used = 0
        segment.append(ch)
        used += w
    if segment:
        yield "".join(segment)


def enable_ansi():
    if os.name != "nt":
        return
    import ctypes

    kernel32 = ctypes.windll.kernel32
    for handle_id in (-11, -12):
        handle = kernel32.GetStdHandle(handle_id)
        mode = ctypes.c_ulong()
        if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            kernel32.SetConsoleMode(handle, mode.value | 0x0004)


class Rolling:
    def __init__(self):
        self.tty = sys.stdout.isatty()
        if self.tty:
            enable_ansi()
        columns = shutil.get_terminal_size((80, 24)).columns
        self.width = max(10, columns - 1 - PREFIX_WIDTH)
        self.lines = []
        self.drawn = False
        if self.tty:
            self.draw()

    def draw(self):
        if not self.tty:
            return
        if self.drawn:
            sys.stdout.write("\033[3A")
        for i in range(ROWS):
            sys.stdout.write("\033[2K")
            if i < len(self.lines):
                style, text = self.lines[i]
                if style == "tool":
                    color = "\033[36m"
                else:
                    color = "\033[2m"
                sys.stdout.write("\033[2m" + PREFIX + "\033[0m" + color + text + "\033[0m")
            elif i == 0 and not self.lines:
                sys.stdout.write("\033[2m" + PREFIX + "思考中…" + "\033[0m")
            sys.stdout.write("\n")
        sys.stdout.flush()
        self.drawn = True

    def push(self, text, style):
        if not self.tty:
            return
        new_lines = []
        for raw in text.splitlines():
            cleaned = clean_line(raw).strip()
            if not cleaned:
                continue
            for piece in wrap_line(cleaned, self.width):
                new_lines.append((style, piece))
        if not new_lines:
            return
        self.lines = (self.lines + new_lines)[-ROWS:]
        self.draw()

    def finish(self, text, error=False):
        if self.tty and self.drawn:
            sys.stdout.write("\033[3A")
            for i in range(ROWS):
                sys.stdout.write("\033[2K")
                if i < ROWS - 1:
                    sys.stdout.write("\033[1B")
            sys.stdout.write("\033[2A\r")
            sys.stdout.flush()
            self.drawn = False
        if text:
            if error:
                stream = sys.stderr if not self.tty else sys.stdout
                if self.tty:
                    stream.write("\033[31m" + text + "\033[0m")
                else:
                    stream.write(text)
                if not text.endswith("\n"):
                    stream.write("\n")
                stream.flush()
            elif self.tty:
                render_markdown(text)
            else:
                sys.stdout.write(text)
                if not text.endswith("\n"):
                    sys.stdout.write("\n")
                sys.stdout.flush()


def agent_extra_args():
    raw = os.environ.get("AI_AGENT_ARGS", "").strip()
    if not raw:
        return []
    return shlex.split(raw)


def run_stream(command, on_event):
    process = subprocess.Popen(
        command,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    error_lines = []
    reader = threading.Thread(target=lambda: error_lines.extend(process.stderr), daemon=True)
    reader.start()
    for raw in process.stdout:
        raw = raw.strip()
        if not raw:
            continue
        on_event(json.loads(raw))
    returncode = process.wait()
    reader.join()
    return returncode, "".join(error_lines)


def chat_dsh(prompt, session_id, renderer):
    path = require_agent("dsh")
    command = [path, "headless", *dsh_model_args(), "--json", *agent_extra_args()]
    if session_id:
        command += ["--session-id", session_id]
    command += ["--", prompt]
    state = {"session": session_id, "finished": False, "error": False}

    def on_event(event):
        if state["finished"]:
            return
        kind = event.get("type")
        if kind == "session":
            state["session"] = event.get("sessionId") or state["session"]
        elif kind == "thinking":
            renderer.push(event.get("text") or "", "thinking")
        elif kind == "tool_call":
            renderer.push("工具：" + (event.get("tool") or ""), "tool")
        elif kind == "error":
            renderer.finish("错误：" + (event.get("message") or ""), error=True)
            state["finished"] = True
            state["error"] = True
        elif kind == "final":
            renderer.finish(event.get("text") or "")
            state["finished"] = True

    returncode, stderr = run_stream(command, on_event)
    if not state["finished"]:
        renderer.finish("")
    if (returncode != 0 or not state["finished"]) and stderr and not state["error"]:
        sys.stderr.write(stderr)
    return returncode, state["session"]


def chat_codex(prompt, session_id, renderer):
    path = require_agent("codex")
    skip = ["--skip-git-repo-check"] if codex_skip_git() else []
    extra = agent_extra_args()
    model = configured_model_args("codex", extra)
    if session_id:
        command = [path, "exec", "resume", "--json", *skip, *model, *extra, session_id, prompt]
    else:
        command = [path, "exec", "--json", *skip, *model, *extra, prompt]
    state = {"session": session_id, "finished": False, "error": False, "last": "", "last_error": ""}

    def on_event(event):
        if state["finished"]:
            return
        kind = event.get("type")
        if kind == "thread.started":
            state["session"] = event.get("thread_id") or state["session"]
        elif kind == "item.completed":
            item = event.get("item") or {}
            item_type = item.get("type")
            if item_type == "reasoning":
                renderer.push(item.get("text") or "", "thinking")
            elif item_type == "agent_message":
                state["last"] = item.get("text") or ""
            elif item_type in ("command_execution", "mcp_tool_call", "file_change"):
                name = item.get("tool") or item_type
                renderer.push("工具：" + name, "tool")
        elif kind == "turn.failed":
            error = event.get("error") or {}
            message = error.get("message") or state["last_error"] or str(error)
            renderer.finish("错误：" + message, error=True)
            state["finished"] = True
            state["error"] = True
        elif kind == "error":
            state["last_error"] = event.get("message") or state["last_error"]
        elif kind == "turn.completed":
            renderer.finish(state["last"])
            state["finished"] = True

    returncode, stderr = run_stream(command, on_event)
    if not state["finished"] and state["last"]:
        renderer.finish(state["last"])
        state["finished"] = True
    if not state["finished"]:
        renderer.finish("")
    if (returncode != 0 or not state["finished"]) and stderr and not state["error"]:
        sys.stderr.write(stderr)
    return returncode, state["session"]


def chat_opencode(prompt, session_id, renderer):
    path = require_agent("opencode")
    extra = agent_extra_args()
    command = [
        path,
        "run",
        "--format",
        "json",
        "--thinking",
        *configured_model_args("opencode", extra),
        *extra,
    ]
    if session_id:
        command += ["--session", session_id]
    command += [prompt]
    state = {"session": session_id, "finished": False, "error": False, "text": ""}

    def on_event(event):
        session = event.get("sessionID")
        if session:
            state["session"] = session
        kind = event.get("type")
        part = event.get("part") or {}
        if kind == "step_start":
            state["text"] = ""
        elif kind == "text":
            state["text"] += part.get("text") or ""
        elif kind in ("reasoning", "thinking") or part.get("type") in ("reasoning", "thinking"):
            renderer.push(part.get("text") or event.get("text") or "", "thinking")
        elif kind == "tool_use":
            renderer.push("工具：" + (part.get("tool") or ""), "tool")
        elif kind == "error":
            error = event.get("error") or {}
            data = error.get("data") or {}
            renderer.finish("错误：" + (data.get("message") or error.get("name") or ""), error=True)
            state["finished"] = True
            state["error"] = True
        elif kind == "step_finish" and part.get("reason") == "stop":
            renderer.finish(state["text"])
            state["finished"] = True

    returncode, stderr = run_stream(command, on_event)
    if not state["finished"]:
        renderer.finish("")
    if (returncode != 0 or not state["finished"]) and stderr and not state["error"]:
        sys.stderr.write(stderr)
    return returncode, state["session"]


def chat_claude(prompt, session_id, renderer):
    path = require_agent("claude")
    extra = agent_extra_args()
    command = [
        path,
        "-p",
        prompt,
        "--output-format",
        "stream-json",
        "--verbose",
        "--include-partial-messages",
        *configured_model_args("claude", extra),
        *extra,
    ]
    if session_id:
        command += ["--resume", session_id]
    state = {"session": session_id, "finished": False, "error": False}

    def on_event(event):
        if state["finished"]:
            return
        kind = event.get("type")
        if kind == "system" and event.get("subtype") == "init":
            state["session"] = event.get("session_id") or state["session"]
        elif kind == "stream_event":
            stream = event.get("event") or {}
            if stream.get("type") == "content_block_delta":
                delta = stream.get("delta") or {}
                if delta.get("type") == "thinking_delta":
                    renderer.push(delta.get("thinking") or "", "thinking")
        elif kind == "assistant":
            message = event.get("message") or {}
            for block in message.get("content") or []:
                if block.get("type") == "thinking":
                    renderer.push(block.get("thinking") or "", "thinking")
                elif block.get("type") == "tool_use":
                    renderer.push("工具：" + (block.get("name") or ""), "tool")
        elif kind == "result":
            state["session"] = event.get("session_id") or state["session"]
            text = event.get("result") or ""
            if event.get("is_error"):
                renderer.finish("错误：" + text, error=True)
                state["error"] = True
            else:
                renderer.finish(text)
            state["finished"] = True

    returncode, stderr = run_stream(command, on_event)
    if not state["finished"]:
        renderer.finish("")
    if (returncode != 0 or not state["finished"]) and stderr and not state["error"]:
        sys.stderr.write(stderr)
    return returncode, state["session"]


def chat_gemini(prompt, session_id, renderer):
    path = require_agent("gemini")
    extra = agent_extra_args()
    command = [
        path,
        *configured_model_args("gemini", extra),
        "-p",
        prompt,
        "--output-format",
        "stream-json",
        *extra,
    ]
    if session_id:
        command += ["--resume", session_id]
    state = {"session": session_id, "finished": False, "error": False, "text": ""}

    def on_event(event):
        if state["finished"]:
            return
        kind = event.get("type")
        if kind == "init":
            state["session"] = event.get("session_id") or state["session"]
        elif kind == "message" and event.get("role") == "assistant":
            state["text"] += event.get("content") or ""
        elif kind == "tool_use":
            renderer.push("工具：" + (event.get("tool_name") or event.get("name") or ""), "tool")
            state["text"] = ""
        elif kind == "error":
            severity = event.get("severity") or ""
            message = event.get("message") or ""
            if severity == "error":
                renderer.finish("错误：" + message, error=True)
                state["finished"] = True
                state["error"] = True
        elif kind == "result":
            if event.get("status") not in ("success", None):
                renderer.finish("错误：Gemini 运行未完成", error=True)
                state["error"] = True
            else:
                renderer.finish(state["text"])
            state["finished"] = True

    returncode, stderr = run_stream(command, on_event)
    if not state["finished"]:
        renderer.finish("")
    if (returncode != 0 or not state["finished"]) and stderr and not state["error"]:
        sys.stderr.write(stderr)
    return returncode, state["session"]


def chat_aider(prompt):
    path = require_agent("aider")
    extra = agent_extra_args()
    return (
        subprocess.run(
            [path, *configured_model_args("aider", extra), *extra, "--message", prompt]
        ).returncode,
        None,
    )


def chat_main(args):
    session_key = os.environ.get("AI_SESSION_KEY", "default")
    prompt = ""
    index = 0
    while index < len(args):
        item = args[index]
        if item == "--session-key":
            if index + 1 >= len(args):
                fail("ai: --session-key 缺少参数", 2)
            session_key = args[index + 1]
            index += 2
        elif item == "--":
            prompt = " ".join(args[index + 1 :])
            break
        else:
            fail("ai: 内部 chat 参数错误", 2)
    if not prompt:
        fail("ai: 没有收到自然语言请求", 2)
    agent, _ = default_agent()
    model_selection = load_model_selections().get(agent)
    key = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in session_key) or "default"
    state_file = cache_dir() / f"chat-{key}.json"
    session_id = None
    if state_file.is_file():
        state = json.loads(state_file.read_text(encoding="utf-8"))
        if (
            state.get("agent") == agent
            and state.get("cwd") == os.getcwd()
            and state.get("model") == model_selection
        ):
            session_id = state.get("session_id")
    if agent == "aider":
        returncode, new_session = chat_aider(prompt)
    else:
        renderer = Rolling()
        if agent == "dsh":
            returncode, new_session = chat_dsh(prompt, session_id, renderer)
        elif agent == "codex":
            returncode, new_session = chat_codex(prompt, session_id, renderer)
        elif agent == "opencode":
            returncode, new_session = chat_opencode(prompt, session_id, renderer)
        elif agent == "claude":
            returncode, new_session = chat_claude(prompt, session_id, renderer)
        elif agent == "gemini":
            returncode, new_session = chat_gemini(prompt, session_id, renderer)
        else:
            fail(f"ai: 不支持的 agent '{agent}'", 2)
    if new_session:
        state_file.parent.mkdir(parents=True, exist_ok=True)
        state_file.write_text(
            json.dumps(
                {
                    "agent": agent,
                    "cwd": os.getcwd(),
                    "model": model_selection,
                    "session_id": new_session,
                },
                ensure_ascii=False,
            )
            + "\n",
            encoding="utf-8",
        )
    return returncode


ZSH_HOOK = """# 自然语言入口：zsh 找不到命令时把整行交给 ai
case ":$PATH:" in
  *":$HOME/.local/bin:"*) ;;
  *) export PATH="$HOME/.local/bin:$PATH" ;;
esac

command_not_found_handler() {
  "$HOME/.local/bin/ai" __chat --session-key "$$" -- "$*"
}
"""

BASH_HOOK = """# 自然语言入口：bash 找不到命令时把整行交给 ai
case ":$PATH:" in
  *":$HOME/.local/bin:"*) ;;
  *) export PATH="$HOME/.local/bin:$PATH" ;;
esac

command_not_found_handle() {
  "$HOME/.local/bin/ai" __chat --session-key "$$" -- "$*"
}
"""

PS_TEMPLATE = """function ai {
    & __PYTHON__ __CLI__ @args
}

if ($ExecutionContext.InvokeCommand.PSObject.Properties['CommandNotFoundAction']) {
    $ExecutionContext.InvokeCommand.CommandNotFoundAction = {
        param($CommandName, $CommandLookupEventArgs)
        $CommandLookupEventArgs.CommandScriptBlock = {
            $prompt = $MyInvocation.Line.Trim()
            & __PYTHON__ __CLI__ __chat --session-key "$PID" -- $prompt
        }.GetNewClosure()
        $CommandLookupEventArgs.StopSearch = $true
    }
} else {
    Write-Warning 'ai: 当前 PowerShell 版本不支持自然语言入口'
}
"""


def upsert_marked(path, start, end, block):
    path = Path(path)
    content = path.read_text(encoding="utf-8") if path.is_file() else ""
    if start in content or end in content:
        if content.count(start) != 1 or content.count(end) != 1:
            fail(f"ai: {path} 中的 {start} 标记不完整或重复")
        before, rest = content.split(start, 1)
        _, after = rest.split(end, 1)
        content = before + block + after
    else:
        if content and not content.endswith("\n"):
            content += "\n"
        if content:
            content += "\n"
        content += block
    if not content.endswith("\n"):
        content += "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def install_powershell(cli_path, touched):
    candidates = []
    for name in ("pwsh", "powershell"):
        found = shutil.which(name)
        if found and found not in candidates:
            candidates.append(found)
    if not candidates:
        return

    def quote(value):
        return "'" + value.replace("'", "''") + "'"

    ps_dir = Path.home() / ".config" / "ai"
    ps_path = ps_dir / "ai.ps1"
    content = PS_TEMPLATE.replace("__PYTHON__", quote(sys.executable)).replace(
        "__CLI__", quote(str(cli_path))
    )
    ps_path.write_text(content, encoding="utf-8")
    touched.append(str(ps_path))

    for exe in candidates:
        command = (
            "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; "
            "$OutputEncoding = [System.Text.Encoding]::UTF8; "
            "$PROFILE.CurrentUserAllHosts"
        )
        result = subprocess.run(
            [exe, "-NoProfile", "-Command", command],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if result.returncode != 0:
            fail(f"ai: 无法读取 {exe} 的 PowerShell profile 路径: {result.stderr.strip()}")
        profile_text = result.stdout.lstrip("\ufeff").strip()
        if not profile_text:
            fail(f"ai: {exe} 未返回 PowerShell profile 路径")
        profile = Path(profile_text)
        block = (
            "# >>> ai-powershell >>>\n"
            ". (Join-Path $HOME '.config/ai/ai.ps1')\n"
            "# <<< ai-powershell <<<\n"
        )
        upsert_marked(profile, "# >>> ai-powershell >>>", "# <<< ai-powershell <<<", block)
        touched.append(str(profile))


def bash_supports_hook():
    bash = shutil.which("bash")
    if not bash:
        return False
    result = subprocess.run(
        [bash, "-c", "printf %s \"${BASH_VERSINFO[0]}\""],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        return False
    return result.stdout.strip().isdigit() and int(result.stdout) >= 4


def install_cli(args):
    if args:
        fail("ai: install 不接受参数", 2)
    ensure_rich()
    home = Path.home()
    bin_dir = home / ".local" / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    source = Path(__file__).resolve()
    target = (bin_dir / "ai_cli.py").resolve()
    if source != target:
        shutil.copyfile(source, target)
    target.chmod(0o644)
    config_root = home / ".config" / "ai"
    config_root.mkdir(parents=True, exist_ok=True)
    touched = [str(target)]

    if os.name == "nt":
        shim = bin_dir / "ai.cmd"
        python = sys.executable.replace("%", "%%")
        shim.write_text(
            "@echo off\n"
            "setlocal DisableDelayedExpansion\n"
            f'"{python}" "%~dp0ai_cli.py" %*\n'
            "exit /b %errorlevel%\n",
            encoding="utf-8",
        )
        touched.append(str(shim))
        path_entries = os.get_exec_path()
        if not any(Path(entry.strip('"')).resolve() == bin_dir.resolve() for entry in path_entries):
            print(f"要在 CMD 中直接使用 ai，请将 {bin_dir} 加入用户 PATH。")
    else:
        shim = bin_dir / "ai"
        shim.write_text(
            "#!/bin/sh\n"
            + "exec "
            + shlex.quote(sys.executable)
            + " "
            + shlex.quote(str(target))
            + ' "$@"\n',
            encoding="utf-8",
        )
        shim.chmod(0o755)
        (config_root / "ai.zsh").write_text(ZSH_HOOK, encoding="utf-8")
        touched += [str(shim), str(config_root / "ai.zsh")]
        if shutil.which("zsh"):
            zshrc = Path(os.environ.get("ZDOTDIR") or home) / ".zshrc"
            block = '# >>> ai-zsh >>>\nsource "$HOME/.config/ai/ai.zsh"\n# <<< ai-zsh <<<\n'
            upsert_marked(zshrc, "# >>> ai-zsh >>>", "# <<< ai-zsh <<<", block)
            touched.append(str(zshrc))
        if bash_supports_hook():
            (config_root / "ai.bash").write_text(BASH_HOOK, encoding="utf-8")
            bashrc = home / ".bashrc"
            block = '# >>> ai-bash >>>\n. "$HOME/.config/ai/ai.bash"\n# <<< ai-bash <<<\n'
            upsert_marked(bashrc, "# >>> ai-bash >>>", "# <<< ai-bash <<<", block)
            touched += [str(config_root / "ai.bash"), str(bashrc)]

    install_powershell(target, touched)

    print("已安装 ai:")
    for item in touched:
        print("  " + item)
    if sys.stdin.isatty() and sys.stdout.isatty():
        interactive_select()
    else:
        auto_select_default()
    print("新开终端或重新加载对应 shell 配置后生效。")
    return 0


def normalize_rest(rest):
    if len(rest) > 1 and all(not arg.startswith("-") for arg in rest):
        return [" ".join(rest)]
    return list(rest)


def has_raw_output_flag(args):
    for arg in args:
        if arg in (
            "-h",
            "--help",
            "-V",
            "--version",
            "--json",
            "--output-format",
            "--format",
            "-o",
        ):
            return True
        if arg.startswith("--output-format=") or arg.startswith("--format="):
            return True
    return False


def should_render_oneshot(agent, rest):
    if not sys.stdout.isatty() or agent == "aider":
        return False
    return not has_raw_output_flag(rest)


def run_oneshot(agent, command, rest):
    if not should_render_oneshot(agent, rest):
        return subprocess.run(command).returncode
    process = subprocess.Popen(
        command,
        stdout=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    output = process.stdout.read()
    returncode = process.wait()
    if output:
        render_markdown(output)
    return returncode


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    args = sys.argv[1:]
    if args and args[0] == "__chat":
        return chat_main(args[1:])
    if args and args[0] in ("-h", "--help"):
        usage()
        return 0
    if args and args[0] == "--list":
        agent_list()
        return 0
    if args and args[0] == "install":
        return install_cli(args[1:])
    if args and args[0] == "doctor":
        return agent_doctor(args[1:])
    if args and args[0] == "use":
        return agent_use(args[1:])
    if args and args[0] == "model":
        return agent_model(args[1:])
    agent = ""
    rest = args
    if args and args[0] in ("-a", "--agent", "--via"):
        if len(args) < 3:
            usage()
            return 2
        agent = args[1]
        rest = args[2:]
    elif args and args[0] in AGENTS:
        agent = args[0]
        rest = args[1:]
    if not agent:
        agent, _ = default_agent()
    if agent not in AGENTS:
        fail(f"ai: 不认识的 agent '{agent}'（支持 {' '.join(AGENTS)}）", 2)
    if not rest and sys.stdin.isatty():
        usage()
        return 1
    rest = normalize_rest(rest)
    command = build_command(agent, rest)
    return run_oneshot(agent, command, rest)


if __name__ == "__main__":
    raise SystemExit(main())
