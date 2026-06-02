---
name: speak-tts
version: 1.0.0
description: 朗读文本 — 调用全局 `speak` 命令，自动排队不重叠，首包 ~0.5s 出声。当用户说「读一下」「念出来」「朗读」或需要 TTS 时使用。
---

# speak-tts Skill

## 内容规范（重要）

朗读前必须对文本做精简处理：
- **只说重点**，去掉铺垫、过渡语、修饰词
- **不读数字堆砌**（如详细数据表、百分比列表），改说"大约多少"或跳过
- **不读技术术语/命令/代码**，改用口语描述或跳过
- **长回复只取结论**，一般不超过 3 句话

示例：把"任务已完成，共修改了 3 个文件：speak.py、tts_core.py、SKILL.md，新增 768 行"精简为"好了，三个文件改完了"。

## 朗读文本

```bash
# 朗读（非阻塞，立即返回任务 ID）
speak --session "$CLAUDE_SESSION_ID" "要朗读的内容"

# 阻塞直到播完
speak --wait --session "$CLAUDE_SESSION_ID" "要朗读的内容"

# 管道输入
echo "要朗读的内容" | speak --session "$CLAUDE_SESSION_ID"

# 状态 / 停止
speak --status
speak --stop
```

行为说明：
- **自动排队**：多条任务串行，不重叠混音
- **首包 ~0.5s 出声**：流式合成边合成边播
- **自启/自退**：daemon 按需启动，空闲 5 分钟退出
- **无需 cd 或 source**：`.env` 中的凭据由 `speak` 自动读取

可选参数：

| 参数 | 说明 |
|------|------|
| `--voice ID` | 音色（默认 `zh_female_vv_uranus_bigtts`） |
| `--rate N` | 语速 -50..100 |
| `--pitch N` | 音调 -12..12 |
| `--volume N` | 音量 -50..100 |
| `--session ID` | 调用方 session ID，记入 history（自动读 `$CLAUDE_SESSION_ID`） |
| `--label TEXT` | 朗读前口播的前缀（自动读 `$SPEAK_LABEL`） |

## 安装

见 [README.md](README.md) 和 `install.sh`。
凭据配置：项目根目录 `.env` 中填写 `MODEL_SPEECH_API_KEY`。
