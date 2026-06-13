from __future__ import annotations

import cgi
import html
import json
import os
import re
import sqlite3
import time
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse


BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
UPLOAD_DIR = BASE_DIR / "uploads"
REPORT_DIR = BASE_DIR / "reports"
DB_PATH = DATA_DIR / "app.db"


def ensure_dirs() -> None:
    DATA_DIR.mkdir(exist_ok=True)
    UPLOAD_DIR.mkdir(exist_ok=True)
    REPORT_DIR.mkdir(exist_ok=True)


def db() -> sqlite3.Connection:
    ensure_dirs()
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with db() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS projects (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                owner TEXT,
                contractor TEXT,
                payload TEXT NOT NULL,
                calculation TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS files (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                project_id INTEGER,
                original_name TEXT NOT NULL,
                stored_name TEXT NOT NULL,
                file_type TEXT,
                size INTEGER NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS reports (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                project_id INTEGER,
                title TEXT NOT NULL,
                path TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )


def now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def number(data: dict, key: str, default: float = 0) -> float:
    try:
        return float(data.get(key, default) or default)
    except (TypeError, ValueError):
        return default


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def build_cashflow(data: dict) -> list[dict]:
    duration = max(1, int(number(data, "duration", 1)))
    delay = max(0, int(number(data, "delayMonths", 0)))
    contract = number(data, "contractAmount")
    total_cost = contract * number(data, "costRatio") / 100
    advance = contract * number(data, "advanceRatio") / 100
    progress_total = contract * number(data, "progressRatio") / 100
    settlement = contract * number(data, "settlementRatio") / 100
    retention = contract * number(data, "retentionRatio") / 100
    rows: list[dict] = []

    for month in range(1, duration + delay + 5):
        income = 0.0
        if month == 1:
            income += advance
        progress_month = month - delay
        if 2 <= progress_month <= duration:
            income += progress_total / max(1, duration - 1)
        if month == duration + delay + 1:
            income += settlement
        if month == duration + delay + 4:
            income += retention

        cost = 0.0
        if month <= duration:
            early_pressure = 1.18 if month <= max(1, round(duration * 0.35)) else 0.92
            cost = total_cost / duration * early_pressure
        rows.append({"month": month, "income": income, "cost": cost, "net": income - cost, "gap": 0.0})

    cumulative = 0.0
    for row in rows:
        cumulative += row["net"]
        row["gap"] = cumulative
    return rows


def score_project(data: dict, rows: list[dict]) -> dict:
    min_gap = min(row["gap"] for row in rows)
    contract = max(1.0, number(data, "contractAmount"))
    peak_gap_ratio = abs(min(0.0, min_gap)) / contract
    payment_total = sum(
        number(data, key)
        for key in ("advanceRatio", "progressRatio", "settlementRatio", "retentionRatio")
    )
    gross_margin = 100 - number(data, "costRatio")
    delay = number(data, "delayMonths")
    owner_credit = number(data, "ownerCredit")
    receivable_quality = number(data, "receivableQuality")

    authenticity = clamp(82 + (8 if round(payment_total) == 100 else -8), 0, 100)
    repayment = clamp(owner_credit - delay * 4 + number(data, "advanceRatio") * 0.25, 0, 100)
    cost_control = clamp(55 + gross_margin * 2.1 - number(data, "duration") * 0.8, 0, 100)
    financing = clamp(receivable_quality * 0.7 + owner_credit * 0.25 - number(data, "retentionRatio") * 0.5, 0, 100)
    cash_safety = clamp(92 - peak_gap_ratio * 140 - delay * 2.5, 0, 100)
    total = (
        authenticity * 0.2
        + repayment * 0.25
        + cost_control * 0.2
        + financing * 0.2
        + cash_safety * 0.15
    )

    level = "低风险"
    tone = "good"
    summary = "项目具备较好融资和承接条件"
    if total < 55:
        level, tone, summary = "高风险", "bad", "不建议大额垫资或无增信授信"
    elif total < 70:
        level, tone, summary = "谨慎", "warn", "可操作，但需补充确权和回款风控措施"
    elif total < 85:
        level, tone, summary = "中低风险", "good", "适合在授信额度和回款监控下推进"

    return {
        "total": round(total),
        "level": level,
        "tone": tone,
        "summary": summary,
        "peakGap": abs(min(0.0, min_gap)),
        "dimensions": [
            ["项目真实性", round(authenticity), "合同付款结构与基础资料完整度"],
            ["回款确定性", round(repayment), "业主信用、付款延迟与预付款覆盖"],
            ["成本可控性", round(cost_control), "毛利空间、工期和成本压力"],
            ["融资可获得性", round(financing), "应收确权质量、业主资信和质保金影响"],
            ["现金流安全性", round(cash_safety), "垫资峰值与延迟回款压力"],
        ],
    }


def recommendations(data: dict, score: dict) -> list[list[str]]:
    finance_amount = round(score["peakGap"] * 1.12)
    recs: list[list[str]] = []
    if score["total"] >= 70 and number(data, "receivableQuality") >= 70:
        recs.append(
            [
                "应收账款保理 / 供应链金融",
                f"建议以已完工进度款和确权应收为基础申请融资，初步建议额度 {finance_amount:,.0f} 万元，重点补齐验收单、进度确认单和付款承诺文件。",
            ]
        )
    if number(data, "advanceRatio") < 10 or number(data, "delayMonths") >= 2:
        recs.append(
            [
                "施工周转授信",
                "项目存在前期垫资压力，建议配置流动资金贷款或循环授信，并按月监控累计资金缺口。",
            ]
        )
    if score["total"] < 70:
        recs.append(
            [
                "增信与承接控制",
                "建议要求业主补充付款来源证明、第三方担保或分阶段结算安排。未完成增信前，不建议扩大材料赊销或承担额外垫资。",
            ]
        )
    else:
        recs.append(
            [
                "项目经营管理",
                "建议建立月度经营看板，持续跟踪成本偏差、工程签证、应收账龄和授信使用率。",
            ]
        )
    return recs


def calculate(data: dict) -> dict:
    rows = build_cashflow(data)
    score = score_project(data, rows)
    return {
        "cashflow": rows,
        "score": score,
        "financeAmount": round(score["peakGap"] * 1.12),
        "recommendations": recommendations(data, score),
    }


def project_row(row: sqlite3.Row) -> dict:
    payload = json.loads(row["payload"])
    return {
        "id": row["id"],
        "name": row["name"],
        "owner": row["owner"],
        "contractor": row["contractor"],
        "payload": payload,
        "calculation": json.loads(row["calculation"]),
        "createdAt": row["created_at"],
        "updatedAt": row["updated_at"],
    }


def safe_filename(name: str) -> str:
    stem = re.sub(r"[^A-Za-z0-9_.\-\u4e00-\u9fff]+", "_", name).strip("._")
    return stem or "file"


def write_report(project_id: int | None, payload: dict, calc: dict) -> dict:
    title = f"{payload.get('projectName') or '工程项目'}融资风控报告"
    filename = f"report_{int(time.time())}_{project_id or 'draft'}.html"
    path = REPORT_DIR / filename
    dims = "".join(
        f"<li>{html.escape(name)}：{value} 分，{html.escape(desc)}。</li>"
        for name, value, desc in calc["score"]["dimensions"]
    )
    recs = "".join(
        f"<li><strong>{html.escape(title)}：</strong>{html.escape(body)}</li>"
        for title, body in calc["recommendations"]
    )
    content = f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>{html.escape(title)}</title>
<style>body{{font-family:Microsoft YaHei,Arial,sans-serif;max-width:880px;margin:40px auto;line-height:1.8;color:#152033}}h1{{font-size:26px}}h2{{margin-top:28px;border-bottom:1px solid #d9e0e8;padding-bottom:6px}}.tag{{display:inline-block;padding:2px 8px;background:#146c63;color:white;border-radius:999px}}</style>
</head><body>
<h1>{html.escape(title)}</h1>
<p><span class="tag">{html.escape(calc["score"]["level"])}</span> 综合评分：{calc["score"]["total"]} 分</p>
<h2>一、项目概况</h2>
<p>{html.escape(payload.get("projectName", ""))}，业主单位为 {html.escape(payload.get("owner", ""))}，施工企业为 {html.escape(payload.get("contractor", ""))}，合同金额 {number(payload, "contractAmount"):,.0f} 万元。</p>
<h2>二、现金流测算</h2>
<p>垫资峰值 {calc["score"]["peakGap"]:,.0f} 万元，建议融资准备额度 {calc["financeAmount"]:,.0f} 万元。</p>
<h2>三、风险评分</h2>
<p>{html.escape(calc["score"]["summary"])}</p><ul>{dims}</ul>
<h2>四、融资与风控建议</h2><ul>{recs}</ul>
<h2>五、资料清单</h2>
<ul><li>工程合同、补充协议、付款节点说明。</li><li>施工进度计划、已完工确认、验收资料。</li><li>预算清单、成本计划、分包与材料采购合同。</li><li>应收账款明细、确权文件、历史回款凭证。</li></ul>
</body></html>"""
    path.write_text(content, encoding="utf-8")
    with db() as conn:
        cur = conn.execute(
            "INSERT INTO reports(project_id, title, path, created_at) VALUES (?, ?, ?, ?)",
            (project_id, title, str(path.relative_to(BASE_DIR)), now()),
        )
        report_id = cur.lastrowid
    return {"id": report_id, "title": title, "path": f"/reports/{filename}"}


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(BASE_DIR), **kwargs)

    def end_headers(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        super().end_headers()

    def do_OPTIONS(self) -> None:
        self.send_response(HTTPStatus.NO_CONTENT)
        self.end_headers()

    def read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length).decode("utf-8") if length else "{}"
        return json.loads(raw or "{}")

    def send_json(self, payload: dict | list, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/api/health":
            self.send_json({"ok": True, "database": str(DB_PATH.relative_to(BASE_DIR))})
            return
        if parsed.path == "/api/projects":
            with db() as conn:
                rows = conn.execute(
                    "SELECT * FROM projects ORDER BY updated_at DESC LIMIT 100"
                ).fetchall()
            self.send_json([project_row(row) for row in rows])
            return
        match = re.match(r"^/api/projects/(\d+)$", parsed.path)
        if match:
            with db() as conn:
                row = conn.execute("SELECT * FROM projects WHERE id=?", (int(match.group(1)),)).fetchone()
            if not row:
                self.send_json({"error": "project not found"}, 404)
                return
            self.send_json(project_row(row))
            return
        super().do_GET()

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/api/calculate":
            self.send_json(calculate(self.read_json()))
            return
        if parsed.path == "/api/projects":
            payload = self.read_json()
            calc = calculate(payload)
            project_id = payload.get("id")
            timestamp = now()
            with db() as conn:
                if project_id:
                    conn.execute(
                        """
                        UPDATE projects
                        SET name=?, owner=?, contractor=?, payload=?, calculation=?, updated_at=?
                        WHERE id=?
                        """,
                        (
                            payload.get("projectName") or "未命名项目",
                            payload.get("owner"),
                            payload.get("contractor"),
                            json.dumps(payload, ensure_ascii=False),
                            json.dumps(calc, ensure_ascii=False),
                            timestamp,
                            project_id,
                        ),
                    )
                    new_id = int(project_id)
                else:
                    cur = conn.execute(
                        """
                        INSERT INTO projects(name, owner, contractor, payload, calculation, created_at, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            payload.get("projectName") or "未命名项目",
                            payload.get("owner"),
                            payload.get("contractor"),
                            json.dumps(payload, ensure_ascii=False),
                            json.dumps(calc, ensure_ascii=False),
                            timestamp,
                            timestamp,
                        ),
                    )
                    new_id = cur.lastrowid
            payload["id"] = new_id
            self.send_json({"project": {"id": new_id, "payload": payload, "calculation": calc}})
            return
        if parsed.path == "/api/uploads":
            self.handle_upload(parsed.query)
            return
        if parsed.path == "/api/reports":
            payload = self.read_json()
            project_id = payload.get("id")
            calc = calculate(payload)
            self.send_json(write_report(project_id, payload, calc))
            return
        self.send_json({"error": "unknown endpoint"}, 404)

    def handle_upload(self, query: str) -> None:
        project_id = None
        parsed = parse_qs(query)
        if parsed.get("project_id"):
            project_id = int(parsed["project_id"][0])
        form = cgi.FieldStorage(fp=self.rfile, headers=self.headers, environ={"REQUEST_METHOD": "POST"})
        file_item = form["file"] if "file" in form else None
        if not file_item or not file_item.filename:
            self.send_json({"error": "missing file"}, 400)
            return
        original = Path(file_item.filename).name
        stored = f"{int(time.time())}_{safe_filename(original)}"
        target = UPLOAD_DIR / stored
        data = file_item.file.read()
        target.write_bytes(data)
        with db() as conn:
            cur = conn.execute(
                """
                INSERT INTO files(project_id, original_name, stored_name, file_type, size, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (project_id, original, stored, self.headers.get("Content-Type"), len(data), now()),
            )
        self.send_json({"id": cur.lastrowid, "name": original, "size": len(data), "path": f"/uploads/{stored}"})


def main() -> None:
    init_db()
    port = int(os.environ.get("PORT", "8787"))
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"工程融资风控工作台已启动: http://127.0.0.1:{port}/index.html", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
