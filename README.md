# Handy 本地后处理：中英整理 + 翻译

给 [Handy](https://handy.computer)（开源语音输入，0.10.x）加上**完全在本机运行**的大模型后处理。

| 按键 | 效果 |
|---|---|
| **左 Option**（按住说话） | 转写 → 本地模型整理：删口头语和重复，只保留改口后的说法，补标点，数字用阿拉伯数字，中英文之间加空格，"第一/第二…"自动排成编号列表 |
| **右 Option**（按住说话） | 说中文 → 粘贴英文（整理和翻译一次完成） |
| Esc | 取消 |

模型是 Qwen3.5-4B（MTP 版，Q4_K_M），由 Homebrew 的 `llama-server` 提供服务，不联网、不花钱。

## 安装 / 恢复

前提：Apple Silicon Mac；已安装 Handy，并至少打开过一次（完成引导）；已安装 Homebrew。

```bash
gh repo clone binkma-v/handy-local-llm ~/models/handy-postprocess
# 没有 gh 时：git clone https://github.com/binkma-v/handy-local-llm.git ~/models/handy-postprocess
cd ~/models/handy-postprocess
./install.sh
```

`install.sh` 依次完成以下几步，可以重复运行：

1. 没有 `llama-server` 时用 Homebrew 装 llama.cpp。
2. 从 Hugging Face 下载模型（约 2.8 GB），并校验 SHA-256。
3. 安装两个开机自启服务（LaunchAgent）：llama-server 和预热脚本。
4. 退出 Handy，备份设置（`settings_store.json.bak-时间`），写入后处理配置和左右键分配，装好翻译钩子，再重新打开 Handy。

卸载：`./uninstall.sh` 会停掉服务、删除钩子，不动 Handy 的其他设置。想彻底恢复，先退出 Handy，再用某个 `settings_store.json.bak-*` 覆盖 `settings_store.json`。

## 组成

```
按下快捷键 ─┬─> Handy 开始录音
            └─> handy-llm-warmup.py 看到日志里的按键事件，模型若已卸载，就先唤醒并缓存 prompt（趁你说话时完成）
松开 ─> Qwen3-ASR 转写
   左 Option：Handy 用 handy-prompt.txt 调 llama-server 整理 ─> 钩子原样放行 ─> 粘贴
   右 Option：Handy 不做后处理 ─> 钩子用 handy-translate-prompt.txt 调 llama-server 翻译 ─> 粘贴
```

| 文件 | 作用 |
|---|---|
| `handy-prompt.txt` | 左键用的中英整理 prompt（装进 Handy 设置，id `zh_en_cleanup`） |
| `handy-translate-prompt.txt` | 右键用的翻译 prompt |
| `handy-translate-hook.py` | Handy 转写钩子（安装为 `~/Library/Application Support/com.pais.handy/hooks/transcription` 的符号链接）。Handy 不会告诉钩子是哪个键触发的，所以从 Handy 日志里读最近一次的录音开始事件 |
| `handy-llm-warmup.py` | 预热脚本：监听 Handy 日志，按键时提前加载模型和对应的 prompt |
| `launchagents/*.plist` | 两个开机自启服务的模板，由 `install.sh` 填入路径 |
| `handy-prompt-v2.txt` | 上一版整理 prompt（没有列表规则），留作对照 |
| `test-results/` | 测试用例、测试脚本和全部结果 |

## 关键设置和原因

| 设置 | 原因 |
|---|---|
| `--reasoning off --temp 0 -n 512` | 关掉思考模式，输出可重复，防止模型停不下来（Handy 不发 max_tokens，#2631） |
| `-b 64 -ub 64` | Qwen3.5 是混合架构，llama-server 只在离 prompt 末尾约一个 batch 的位置存缓存点。默认 batch 太大，缓存点落不到固定前缀里，每次都要重读整个 prompt（约 1 秒）；改成 64 后，短句降到约 0.3 秒 |
| `--spec-type draft-mtp --spec-draft-n-max 6` | 用模型自带的 MTP 头做推测解码，长段落快 35–45%，输出不变。ngram 推测解码没用：标点和空格一改，原文就对不上了 |
| `--sleep-idle-seconds 300` | 闲置 5 分钟卸载模型，内存从约 3.5 GB 降到约 0.2 GB |
| `--parallel 1` | 一个槽位就够：llama-server 会把整理和翻译两份 prompt 缓存都存在内存里（cache-ram）。开两个槽位要多占约 1.5 GB |
| Handy 模型名 `qwen3.5-4b` | 模型名为空时 Handy 会悄悄跳过后处理（#2630） |
| 左右键分工靠钩子 | Handy 不支持按键各配各的 prompt，相关 PR（#2149、#2169）都被作者拒绝了 |
| Handy 日志级别 debug | 钩子和预热脚本都读日志里的 `handy-keys event: binding=…, state=Pressed` 和 `TranscribeAction::start called for binding: …`。Handy 升级后如果改了这两行的格式，预热会失效，右键会直接粘贴中文原文，都不会出错 |
| 脚本请求一律绕过代理 | 防止系统代理劫持 localhost（#2577） |

## 实测（M4 Pro，24 GB，2026-12-09）

| 情况 | 耗时 |
|---|---|
| 短句（模型已加载） | 约 0.33 秒 |
| 长段落（200–600 字） | 1.0–1.7 秒 |
| 闲置 5 分钟后的第一句，不预热 | 约 2 秒；如果模型文件已被挤出系统缓存，最长约 5 秒 |
| 同上，有预热（说话 ≥ 3 秒） | 约 0.3 秒 |
| 右键翻译 | 0.3–1.2 秒 |
| 内存 | 加载时约 3.5 GB，闲置时约 0.2 GB |

比较过但没采用的方案（详见 `test-results/`）：

- **VoxFlow Rewrite 2B**：会执行口述里的请求（比如真的去翻译），会改人名，会删内容。
- **Qwen3.5-4B Q3_K_M**：只省 0.4 GB，质量下降。
- **Ollama 0.40**：跑 GGUF 时底层就是一份 llama-server，却用不上前缀缓存，短句约 1.0 秒；MLX 版快，但会改错内容（"两点半"变成"1:30"），还删句子。
- **Apple Intelligence**：当时模型显示不可用，没有测。

## 已知问题

- 修不了同音字（例如"审稿人"识别成"申稿人"），这是语音识别的错误。
- 开头有口头语时的改口（"嗯那个…三点，不对，四点"）有时整理不掉。
- MTP 版模型在 1 条长段落上没删掉口头语，其余和原版一致。
- 翻译偶尔会把一个小分句合并掉。
- Handy 在调用钩子之前就把文字存进了历史，所以右键的历史记录只有中文原文；译文记在 `~/Library/Logs/handy-translate.log`。

## 日志

| 内容 | 位置 |
|---|---|
| llama-server | `~/Library/Logs/llama-server-handy.log` |
| 预热脚本 | `~/Library/Logs/handy-llm-warmup.log`（生效时会记一行 `warmed …`） |
| 翻译钩子 | `~/Library/Logs/handy-translate.log` |
| Handy | `~/Library/Logs/com.pais.handy/handy.log` |

## 重新测试

改 prompt 或换模型后，用下面这条命令重跑全部用例（M4 Pro 上约 3 分钟）：

```bash
test-results/engines-20261209/run_llama_variant.sh 新名字 qwen35-4b-mtp-q4km/Qwen3.5-4B-MTP-Q4_K_M.gguf --spec-type draft-mtp --spec-draft-n-max 6
```

它会在 8097 端口另起一个测试用的 llama-server，参数和正式服务相同（只是闲置卸载缩短到 8 秒，方便测冷启动），再用 `handy-prompt.txt` 跑完 `test-results/cases*.json` 里的全部用例，最后停掉测试服务器。结果写到 `test-results/engines-20261209/bench_新名字.json`，和旧的结果文件对比输出即可。要测别的 prompt，在命令前加 `PROMPT=文件路径`。

4B 模型对 prompt 措辞很敏感，改一处就可能让别的用例变差，所以每次修改后都要把全部用例重跑一遍。
