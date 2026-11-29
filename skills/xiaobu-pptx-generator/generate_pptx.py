import argparse
import json
import sys
from pathlib import Path

from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE
from pptx.util import Inches, Pt


def _chunk(items, n):
    if n <= 0 or not items:
        return []
    k, m = divmod(len(items), n)
    chunks = []
    i = 0
    for j in range(n):
        size = k + (1 if j < m else 0)
        chunks.append(items[i:i + size])
        i += size
    return chunks


def _add_bar_chart(slide, data):
    chart_data = CategoryChartData()
    chart_data.categories = [str(i + 1) for i in range(len(data))]
    chart_data.add_series("数值", data)
    slide.shapes.add_chart(
        XL_CHART_TYPE.COLUMN_CLUSTERED,
        Inches(1.5), Inches(3.2), Inches(10.3), Inches(3.6),
        chart_data,
    )


def generate_light_pptx(topic, points, page_num, output, data=None):
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)

    title_slide = prs.slides.add_slide(prs.slide_layouts[0])
    title_slide.shapes.title.text = topic
    if len(title_slide.placeholders) > 1:
        title_slide.placeholders[1].text = "价值投资研究材料"

    content_count = max(int(page_num) - 1, 0)
    if data and content_count == 0:
        content_count = 1
    chunks = _chunk(points, content_count)
    while len(chunks) < content_count:
        chunks.append([])

    content_slides = []
    for idx, chunk in enumerate(chunks):
        slide = prs.slides.add_slide(prs.slide_layouts[1])
        slide.shapes.title.text = topic if content_count == 1 else f"{topic}（{idx + 1}/{content_count}）"
        body = slide.placeholders[1].text_frame
        body.clear()
        for j, point in enumerate(chunk):
            para = body.paragraphs[0] if j == 0 else body.add_paragraph()
            para.text = point
            para.font.size = Pt(22)
        content_slides.append(slide)

    if data:
        _add_bar_chart(content_slides[-1], data)

    output_path = Path(output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(output_path))
    return output_path


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Generate a light research presentation.")
    parser.add_argument("--topic", required=True)
    parser.add_argument("--points", required=True, help="Comma-separated bullet points")
    parser.add_argument("--page-num", type=int, default=5, dest="page_num")
    parser.add_argument("--output", required=True)
    parser.add_argument("--data", default=None, help="Comma-separated bar chart values")
    parser.add_argument("--json", action="store_true", dest="as_json")
    args = parser.parse_args()

    points = [p.strip() for p in args.points.split(",") if p.strip()]
    data = [float(x) for x in args.data.split(",") if x.strip()] if args.data else None

    output_path = generate_light_pptx(args.topic, points, args.page_num, args.output, data)

    if args.as_json:
        print(json.dumps({
            "output": str(output_path),
            "topic": args.topic,
            "slides": args.page_num,
            "points": len(points),
            "data": data,
        }, ensure_ascii=False))
    else:
        print(str(output_path))


if __name__ == "__main__":
    main()
