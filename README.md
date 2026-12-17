# Kuri_Git

kuri72 的代码仓库。

## 说明

初次初始化，内容待补充。

## 开始使用

```bash
git clone https://github.com/kuri-72/Kuri_Git.git
```

## 目录结构

```text
.
├── README.md            本文件
├── AGENTS.md            AI 助手协作规则
├── .gitignore
├── .gitattributes       统一 LF 换行
├── docs/                可行性文档、讨论存档
├── k230/                K230 项目代码
└── xiao72/              小72 灯控链路（文本→意图→协议→STM32 PWM）
    ├── assistant/       语音助手（悬浮窗版）：热键、ASR、流式对话、逐字播报
    ├── docs/            协议规格、项目章程、能力边界、教学台
    ├── firmware/        STM32 C：解析器/板级对接/OLED/PC模拟器
    └── host/            PC Python：意图识别/状态合并/串口/一致性验证
```

## 多设备同步（三台设备）

核心只有一句话：**改之前先拉（pull），改完就推（push）**。

### 新设备第一次使用

```bash
# 1. 安装 Git for Windows（https://git-scm.com/download/win）

# 2. 设置身份（必须和 GitHub 账号对应，否则提交不算你的）
git config --global user.name  "kuri72"
git config --global user.email "345989840+kuri-72@users.noreply.github.com"

# 3. 克隆仓库
git clone https://github.com/kuri-72/Kuri_Git.git

# 4. 第一次 push 时会弹出 GitHub 登录窗口，授权一次即可，之后不用再登录
```

### 日常：每次开始工作前

```bash
git pull
```

### 日常：改完之后

```bash
git add -A
git commit -m "说明这次改了什么"
git push
```

### 三台设备的正确顺序

假设 A、B、C 三台设备：

1. 在 A 改完 → `push`
2. 换到 B 之前 → **先 `pull`**，再改，改完 `push`
3. 换到 C 之前 → **先 `pull`**，再改，改完 `push`

只要每次都遵守「先 pull 再改」，就不会冲突。

### 如果 push 被拒绝

说明别的设备先推了新提交，你的本地落后了。按顺序执行：

```bash
git pull
git push
```

### 两个必须记住的禁忌

- **不要在没 pull 的情况下直接 push**，尤其是隔了很久才打开另一台设备。
- **不要用 `git push --force`**，除非你清楚地知道要丢弃远端内容。

### 设备角色（2026-10-22 确定）

各设备的仓库路径与认证方式，**以 [`AGENTS.md`](AGENTS.md) 的「设备与认证」一节为准**——那里只维护一份，避免两处写不一致。

- **主设备（主场）**：`DESKTOP-EMH2SNR`（ROG），承担主要开发和正式提交。
- **同步设备**：流程相同，开始前 `git pull`，结束后 `add` → `commit` → `push`。
- **每台只按自己那一行配置**，不要照抄别的设备（主设备用 SSH，同步设备 1 用 HTTPS）。
- 所有设备都**不要**把仓库放进 OneDrive 等自动同步目录。
- 主设备也要「先 pull 再改」，不要因为它是主场就跳过。
- 判断同步是否正常，一条命令就够：`git status -sb` 显示 `## main...origin/main` 且没有 ahead / behind。

## 交接给 AI 助手（换新设备时用）

换到新设备时，把这一节连同上面的内容一起发给 AI 助手，并授予完整权限。

仓库根目录的 `AGENTS.md` 写明了 AI 助手的 pull / push 协作规则，克隆后会自动生效，不用每次口述。

### 任务目标

在这台新设备上配置好 Git 环境，克隆本仓库，并保证能正常 pull / push。

### 关键信息

- 仓库地址：`https://github.com/kuri-72/Kuri_Git.git`
- 分支：`main`
- 提交身份：`kuri72` / `345989840+kuri-72@users.noreply.github.com`
- **邮箱必须使用上面的 noreply 地址，绝对不要用真实邮箱**（用户明确不希望邮箱公开）

### 执行步骤

1. 检查 Git 是否安装：`git --version`。未安装则用 `winget install --id Git.Git -e` 安装。
2. 设置全局身份：
   ```bash
   git config --global user.name  "kuri72"
   git config --global user.email "345989840+kuri-72@users.noreply.github.com"
   ```
3. 克隆仓库到用户指定目录（默认桌面），**不要放在 OneDrive 等自动同步目录里**。
4. 验证：`git ls-remote origin` 能读到 `refs/heads/main`，且 SHA 与本地 `git rev-parse HEAD` 一致。
5. 首次 push 会弹出 GitHub 浏览器授权窗口，**需要用户本人手动完成登录**，助手无法代为点击。

### 已知环境问题（Windows + DeepSeek Harness 沙箱）

- 受限沙箱下 Git 的 schannel TLS 后端会报 `SEC_E_NO_CREDENTIALS`，解决办法：
  ```bash
  git config --global http.sslBackend openssl
  ```
- Git Credential Manager 在受限沙箱下会直接崩溃（退出码 `0xE0434352`），**认证环节需要完整权限**（danger-full-access）。
- Git 可能不在 PATH 中，常见位置：`C:\Program Files\Git\cmd\git.exe`。
- 本地代理（如 Clash Verge，端口 7897）访问 GitHub 可能失败：此时**让 Git 走直连**，不要配 `http.proxy`。
- 网络不稳时 `git push` 会报 `Connection was reset`，这是暂时的，重试若干次通常能成功。

### 禁止事项

- **不要执行 `git push --force`**，除非用户明确要求。
- **不要提交 `.env`、密钥、密码、token**。
- **不要改写已有提交历史**（`rebase`、`filter-branch`、`commit --amend` 等），除非用户明确要求。

### 验收标准

- `git log --format="%ae"` 输出的邮箱**全部**是 noreply 地址。
- `git status -sb` 显示 `## main...origin/main`，无 ahead / behind。
- `git ls-remote origin` 的 `main` SHA 与本地 `HEAD` 一致。

## 注意

- 邮箱使用 GitHub 的 noreply 地址，不会暴露真实邮箱。
- `pull` / `push` 是 Git 自身的命令，**与 VSCode 无关**；VSCode 只是可选的可视化外壳。
- `.gitignore` 已排除 `.env`、`*.pem`、`*.key` 等敏感文件，**不要把密码或密钥提交进仓库**（公开仓库任何人都能看到，即使之后删除，历史里仍在）。

## 许可证

尚未指定。如需开源，可在此处添加 LICENSE 文件。
