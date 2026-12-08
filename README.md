# TrueFit · 防幻觉 AI 岗位匹配与简历深挖 Agent

> 面向在校生求职互联网 / AI 实习的轻量 AI-Native 产品：**先出整份简历诊断与精炼初稿，再针对 1~2 段核心经历进行 ≤3 轮防幻觉追问深挖与独立核查，附带高频面试追问。**

## 核心特性
- **多模态 JD 拆解（N1）**：支持直接上传招聘软件 JD 截图（`glm-4v-flash` 视觉解析）或粘贴文本，过滤界面噪声并结构化提取硬性门槛、高频词与岗位表达风格。
- **整份诊断与精炼初稿（N2）**：支持 `.docx` / `.pdf` / 纯文本简历本地解析，仅基于原简历真实事实生成匹配分、核心差距诊断与精炼单页简历 Demo（支持一键复制与单页 PDF 打印）。
- **防幻觉追问状态机（N3）**：针对 1~2 段核心经历，按「业务场景与痛点 → 个人方案权衡 → 量化结果」进行 **≤3 轮**聚焦追问；支持「没做过，跳过」快捷标记，实时锁定**事实白名单**。
- **事实约束改写 + 独立核查器（N4 Guardrail）**：强制 2~4 字短小标题、控字数、去 AI 套话并标注事实来源；叠加独立 Fact-Checker LLM + 规则数字校验，检出越界信息交互标红。
- **内置评测与埋点**：自带 `eval/run_eval.py`（V1 单 Prompt 基线 vs V2 TrueFit 对比评测）与 `logs/events.jsonl` 实时内测采纳率看板。

## 快速启动
```bash
pip install -r requirements.txt
# 确认 .env 中已填写 ZHIPU_API_KEY
python app.py
# 浏览器打开 http://127.0.0.1:5050
```

## 运行 V1 vs V2 自动评测
```bash
python eval/run_eval.py
```
结果将输出至 `eval/eval_results.csv` 与 `eval/eval_summary.md`。
