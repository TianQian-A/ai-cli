# ai-cli

在终端里直接用自然语言调用本机已安装的 AI coding agent。

## 功能

- 统一入口 `ai`：使用默认 agent，也可以临时指定任意已安装的 agent。
- 持久化切换默认 agent，并可按 agent 保存模型选择。
- 在 zsh、Bash 4+ 和 PowerShell 中直接输入自然语言，自动交给默认 agent。
- 结构化事件流支持三行滚动思考预览、工具调用状态和会话续接：`dsh`、`codex`、`opencode`、`claude`、`gemini`；`aider` 使用原生输出。
- `install` 交互式扫描本机模型配置，提示选择默认 agent 和模型。

## 支持的 agent

`dsh`、`codex`、`opencode`、`claude`、`gemini`、`aider`

脚本会自动查找对应的可执行文件。`dsh` 找不到时可通过 `DSH_BIN` 指定 DeepSeek Harness 的 `dsh` 启动器路径。

## 依赖

- Python 3.11 及以上
- Windows 可用 CMD 或 PowerShell。直接输入自然语言需要支持 `CommandNotFoundAction` 的 PowerShell
- macOS / Linux 可用 zsh 或 Bash 4 及以上
- 对应的 agent CLI
- Markdown 渲染使用 `rich`；缺失时安装过程会自动安装到 `~/.local/share/ai/vendor`
- 扫描 DSH/Aider 的 YAML 配置时需要 PyYAML；交互式扫描缺失时会提示安装到 `~/.local/share/ai/vendor`，非交互环境跳过扫描

## 安装

macOS / Linux 一行安装：

```sh
curl -Ls https://github.com/TianQian-A/ai-cli/releases/latest/download/install.sh | sh
```

Windows PowerShell 一行安装：

```powershell
irm https://github.com/TianQian-A/ai-cli/releases/latest/download/install.ps1 | iex
```

安装脚本会从最新 release 下载 `ai_cli.py` 并执行安装；交互式终端中会继续扫描模型配置并提示选择。

手动下载单文件脚本：

```sh
curl -L -o ai_cli.py https://github.com/TianQian-A/ai-cli/releases/latest/download/ai_cli.py
python3 ai_cli.py install
```

Windows PowerShell：

```powershell
Invoke-WebRequest -Uri https://github.com/TianQian-A/ai-cli/releases/latest/download/ai_cli.py -OutFile ai_cli.py
py -3 ai_cli.py install
```

从源码安装：

```sh
git clone https://github.com/TianQian-A/ai-cli.git
cd ai-cli
python3 ai_cli.py install
```

Windows 从源码安装时，在仓库根目录执行 `py -3 ai_cli.py install`，或从任意目录执行 `py -3 "C:\路径\ai-cli\ai_cli.py" install`。

安装会写入：

- `~/.local/bin/ai_cli.py`：核心脚本
- `~/.local/bin/ai`：Unix 命令入口
- `%USERPROFILE%\.local\bin\ai.cmd`：Windows CMD 命令入口
- `~/.config/ai/ai.zsh`：zsh 入口
- `~/.config/ai/ai.bash`：Bash 4+ 入口
- `~/.config/ai/ai.ps1`：PowerShell 入口
- 在 `~/.zshrc`、`~/.bashrc` 或 `$PROFILE.CurrentUserAllHosts` 中追加带标记的加载片段

重复执行 `install` 会更新文件，不会重复追加配置片段。

交互式安装先列出已安装的 agent（并显示就绪状态），再扫描所选 agent 的模型配置。选择模型编号后，`ai` 会保存该 agent 的模型。直接回车保留已有的模型设置，输入 `0` 恢复使用 agent 自身的模型配置。非交互安装会跳过选择菜单；只有一个就绪 agent 时会自动设为默认，多个或没有就绪 agent 时保持未设置并打印下一步提示，不会固定回退到 `dsh`。

安装完成后，在终端重新加载 shell 配置或新开终端。

在 CMD 中使用 `ai "任务"` 或 `ai use`。若 `%USERPROFILE%\.local\bin` 尚未加入用户 `PATH`，请添加该目录后重新打开终端。

## 使用

```sh
ai 帮我看看当前目录有哪些文件
ai codex "运行测试并总结失败原因"
ai -a claude "解释这个仓库的目录结构"
```

普通任务文字可以不加引号，`ai` 会将空格分开的文字合并成一条提示词。传递 agent 选项时，建议用引号包住任务文字。包含 `&`、`|` 等 shell 特殊字符时，也应按当前 shell 的规则引用。

切换默认 agent：

```sh
ai use codex
ai use dsh
ai use          # 查看当前默认 agent、模型和就绪状态
ai --list       # 查看 agent 就绪状态、安装情况
ai doctor       # 检查 agent、profile、模型和凭据配置
ai doctor dsh   # 只检查指定 agent
```

优先级从高到低：命令行显式指定、环境变量 `AI_AGENT`、保存的默认值。没有保存默认值时，如果只有一个就绪 agent 会自动使用它；多个就绪 agent 时需要运行 `ai use <agent>` 选择；没有就绪 agent 时运行 `ai doctor` 查看原因。

`ai doctor` 会列出可执行文件、DSH 的 profile/模型/凭据变量名和权限状态；只显示环境变量名，不显示密钥值。其他 agent 的登录状态由 agent 自身管理，doctor 不做在线验证。

各 agent 的模型选择独立保存。切回某个 agent 时，`ai` 会自动使用之前为它保存的模型。

```sh
ai model                  # 为当前 agent 选择模型
ai model opencode         # 为指定 agent 选择模型，默认 agent 保持原样
ai model opencode --list  # 查看从配置中扫描到的模型
ai model opencode --reset # 恢复使用 OpenCode 自身的模型配置
```

`ai model` 在交互式终端中按编号选择，在非交互环境中列出模型。更换模型后，shell 的自然语言入口会为新模型开启新会话。

额外参数可以用 `AI_AGENT_ARGS` 传给自然语言入口，例如：

```sh
export AI_AGENT_ARGS='-m auto/gpt-6.3-astra'
```

DSH 的可执行文件路径可以用 `DSH_BIN` 指定：

```sh
export DSH_BIN=/path/to/dsh
```

## 输出格式化

终端中最终答案会按 Markdown 渲染，支持标题、列表、代码块、表格和行内样式。管道或重定向时保留原始文本；`--json`、`--output-format`、`--format` 等结构化输出参数保持原样。直接 `ai` 命令和自然语言入口都会渲染，`aider` 维持其原生输出。

## 模型配置

默认配置保存在 `~/.config/ai/`，Windows 使用 `%APPDATA%\ai\`。可以通过 `AI_CONFIG_DIR` 指定目录。

- `agent`：当前默认 agent
- `models.json`：各 agent 的模型选择
- `dsh-model.patch.yml`：DSH 默认模型的 `--patch` 覆盖文件

扫描来源：

- `dsh`：headless profile 的合成配置及 `~/.dsh/profiles/headless/cordis*.yml`、`~/.dsh/settings.yaml`
- `codex`：`~/.codex/config.toml` 及 `model_catalog_json`
- `opencode`：`~/.config/opencode/opencode.json`、`opencode.jsonc`
- `claude`：`~/.claude/settings*.json` 中的已配置模型
- `gemini`：`~/.gemini/settings.json` 中的已配置模型
- `aider`：`.aider.conf.yml` 中的已配置模型

模型扫描只读取本地配置，不查询 provider 的在线模型列表，也不验证凭据是否有效。找不到 `dsh`、`codex` 等 agent 的当前模型配置时，会保留 agent 自身的默认配置。

## DSH headless

- 当前 DSH 的 shipped profile 会在首次运行时自动创建 `headless` profile；`ai-cli` 不手工改写或复制 DSH profile。
- DSH headless 默认不使用 DSH GUI 保存的凭据存储。API Key 路由从启动环境、当前目录 `.env`、`$DSH_HOME/.env` 读取；默认 `deepseek-official` 路由通常需要 `DEEPSEEK_API_KEY`，自定义 provider 使用配置中的 `apiKeyEnv`。
- 确实需要使用 GUI 已保存的凭据时，按 DSH 文档显式添加凭据相关 patch；安装流程不会自动启用。默认语言模型模板和自定义模型都通过 DSH 自己的配置组合，模型选择只写入 `agent-default-model` 的覆盖 patch。
- DSH headless 没有交互审批通道；需要审批的工具调用会被拒绝。`ai-cli` 默认不附加放宽权限的参数，`AI_AGENT_ARGS` 由用户显式控制。

## 流水线

- `.github/workflows/ci.yml`：在 `main` 推送和 Pull Request 上运行，覆盖 Ubuntu、macOS、Windows 与 Python 3.11、3.13。
- `.github/workflows/release.yml`：推送 `vX.Y.Z` 标签或通过 Actions 手动触发，运行测试后创建 GitHub Release，并上传 `ai_cli.py`、`install.sh`、`install.ps1`、`SHA256SUMS`。手动触发时填写版本号，例如 `v0.2.1`。

```sh
git tag v0.2.1
git push origin v0.2.1
```

## 说明

- 自然语言入口在 shell 找不到对应命令时触发。已经存在的命令仍然由 shell 执行，拼错命令也可能被当作自然语言请求发送给 AI。
- Bash 入口需要 Bash 4 及以上；macOS 自带的 Bash 3.2 会被安装器跳过。
- PowerShell 入口通过 `$PROFILE.CurrentUserAllHosts` 加载；如果当前 PowerShell 不支持 `CommandNotFoundAction`，仍可使用 `ai` 命令，但不会拦截自然语言输入。
- 三行滚动预览使用各 agent 的 JSON 事件流；没有对应事件流的输出按 agent 原生格式显示。
