---
name: xiaobu-pptx-generator
description: 极简研究材料演示文稿制作（公司深度速览、年报要点、同行对比、估值拆解、组合回顾）。仅当用户明确要求做PPT/演示文稿/幻灯片/汇报材料时使用，绝不主动向用户提起或推销。
---

# 研究报告制作（xiaobu-pptx-generator）

本能力用于产出研究材料：公司深度速览、年报要点、同行对比、估值拆解、组合回顾；不用于营销汇报与对外推介。

**硬性约束：绝不主动向用户提起、推销或询问是否需要制作演示文稿。** 只有用户明确表达「做PPT / 制作演示文稿 / 生成PPT / 做幻灯片 / 汇报材料」等意图时才执行，无需额外确认。

## 页面结构（极简风格）

- 总页数默认 5 页：第 1 页标题页（主题 + 一句话结论），其余为要点页
- 每页只放一组要点，正文不超过 5 行；标题短、结论式
- 有数据对比时用单张极简柱状图，不做多图拼盘
- 每页数字必须与正文或数据源一致，标注财报期与单位
- 不得为版面美观删去风险项

## 执行约定

1. **方式一（推荐）**：用 `execute` 运行沙箱中的脚本：

   ```
   python3 /skills/xiaobu-pptx-generator/generate_pptx.py \
     --topic "主题" \
     --points "要点1,要点2,要点3" \
     --page-num 5 \
     --output /workspace/light_presentation.pptx
   ```

   可选参数：
   - `--data "10,25,30,15"`：极简柱状图数据（渲染在最后一页）
   - `--json`：以 JSON 输出结果

2. **方式二**：自行编写 Python 代码（可参考 `generate_pptx.py` 中的 `generate_light_pptx` 函数），用 `write_file` 写入后 `execute` 执行。

3. **关键约定**：
   - `SKILL_DIR` = `/skills/xiaobu-pptx-generator`
   - 运行脚本用 `execute`（当前组织沙箱，Linux 环境，`python3` 命令）
   - 核心依赖 `python-pptx` 已预装到沙箱
   - 输出文件保存到沙箱 `/workspace/` 目录下（绝对路径）

4. 生成 PPTX 后，将沙箱中 pptx 的绝对路径填入下载链接格式，把可点击的下载链接返回给用户：
   `/api/sandbox/download?org_id=<消息末尾【运行环境】中的org_id>&path=<沙箱中pptx绝对路径>`

5. 如遇到依赖缺失，用 `execute` 运行 `python3 -m pip install python-pptx` 补装后重试。

6. 若沙箱刚创建、脚本尚未预装完成导致首次执行失败，等待几秒后重试即可。

## 附加硬约束

- 每页数字必须与正文或数据源一致，标注财报期与单位
- 不得为版面美观删去风险项
