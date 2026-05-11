#!/usr/bin/env python3
"""
Task Agent — 任务管理智能体后端
用法: python3 server.py          # 启动服务，默认 http://localhost:8765
      python3 server.py --port 9000  # 指定端口
"""
import json
import os
import re
import uuid
import sys
from typing import Optional
from datetime import datetime, date, timedelta
from http.server import HTTPServer, SimpleHTTPRequestHandler
from urllib.parse import urlparse, parse_qs

PORT = int(sys.argv[2]) if len(sys.argv) > 2 and sys.argv[1] == "--port" else 8765
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
TASKS_FILE = os.path.join(BASE_DIR, "tasks.json")
CONFIG_FILE = os.path.join(BASE_DIR, "config.json")
STATIC_DIR = BASE_DIR  # 静态文件从项目根目录提供

# ─── 日期工具 ──────────────────────────────────────────────

WEEKDAYS = {"周一":0,"周二":1,"周三":2,"周四":3,"周五":4,"周六":5,"周日":6,
            "星期一":0,"星期二":1,"星期三":2,"星期四":3,"星期五":4,"星期六":5,"星期日":6}

def parse_date(text: str) -> Optional[str]:
    """将中文日期表述解析为 YYYY-MM-DD，支持: 今天/明天/后天/周X/下周X/N天后/YYYY-MM-DD/M月D日"""
    today = date.today()
    t = text.strip()

    if t in ("今天", "今日"): return str(today)
    if t in ("明天", "明日"): return str(today + timedelta(days=1))
    if t in ("后天", "后日"): return str(today + timedelta(days=2))

    # N天后 / N天内
    m = re.match(r'(\d+)\s*天后', t)
    if m: return str(today + timedelta(days=int(m.group(1))))

    # 下周X
    m = re.match(r'下周\s*([一二三四五六日天])', t)
    if m:
        target = WEEKDAYS.get("周"+m.group(1), 0)
        days_ahead = (target - today.weekday()) + 7
        return str(today + timedelta(days=days_ahead))

    # 周X
    m = re.match(r'周\s*([一二三四五六日天])', t)
    if m:
        target = WEEKDAYS.get("周"+m.group(1), 0)
        days_ahead = target - today.weekday()
        if days_ahead < 0: days_ahead += 7
        return str(today + timedelta(days=days_ahead))

    # 下周X (完整)
    m = re.match(r'下周\s*(\d+)', t)
    if m:
        w = int(m.group(1))
        target = w if w < 7 else 0
        days_ahead = (target - today.weekday()) + 7
        return str(today + timedelta(days=days_ahead))

    # YYYY-MM-DD / YYYY/MM/DD
    m = re.match(r'(\d{4})[-/](\d{1,2})[-/](\d{1,2})', t)
    if m: return f"{int(m.group(1)):04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"

    # M月D日 / M月D号
    m = re.match(r'(\d{1,2})\s*月\s*(\d{1,2})\s*[日号]?', t)
    if m:
        return f"{today.year:04d}-{int(m.group(1)):02d}-{int(m.group(2)):02d}"

    return None

# ─── NLP 解析 ──────────────────────────────────────────────

def parse_task_text(text: str) -> list[dict]:
    """
    从自然语言中提取任务。
    支持多任务（换行分隔），每条格式:
      [人名] [时间] 前/前完成 [任务描述]
      [人名] 负责 [任务]，截止 [时间]
      [人名]：[任务]，[时间]
    """
    tasks = []
    lines = [l.strip() for l in text.split("\n") if l.strip()]

    for line in lines:
        person, task_desc, deadline = None, "", None

        # 模式1: 安排XX在YY前完成ZZ / XX在YY前完成ZZ
        m = re.match(r'(?:安排\s*)?(.+?)\s*在\s*(.+?)\s*(?:之前|前)\s*完成\s*(.+)', line)
        if m:
            person, date_str, task_desc = m.group(1).strip(), m.group(2).strip(), m.group(3).strip()

        # 模式2: XX 负责 YY，截止 ZZ / XX 负责 YY，ZZ 前完成
        if not person:
            m = re.match(r'(.+?)\s*负责\s*(.+?)[，,]\s*(?:截止|于)\s*(.+)', line)
            if m:
                person, task_desc, date_str = m.group(1).strip(), m.group(2).strip(), m.group(3).strip()

        # 模式3: XX: YY，ZZ / XX：YY，ZZ 前
        if not person:
            m = re.match(r'(.{1,4})\s*[：:]\s*(.+?)[，,]\s*(.+?)(?:前|完成|截止)?$', line)
            if m:
                person, task_desc, date_str = m.group(1).strip(), m.group(2).strip(), m.group(3).strip()

        # 模式4: 截止ZZ，XX完成YY / ZZ前，XX完成YY
        if not person:
            m = re.match(r'(?:截止|于)?\s*(.+?)\s*(?:前|之前)\s*[，,]?\s*(.+?)\s*(?:完成|需要)\s*(.+)', line)
            if m:
                date_str, person, task_desc = m.group(1).strip(), m.group(2).strip(), m.group(3).strip()

        # 模式5: XX 需要 在 ZZ 前 完成 YY
        if not person:
            m = re.match(r'(.+?)\s*(?:需要|要)\s*(?:在\s*)?(.+?)\s*(?:前|之前)\s*完成\s*(.+)', line)
            if m:
                person, date_str, task_desc = m.group(1).strip(), m.group(2).strip(), m.group(3).strip()

        if not person:
            continue

        deadline = parse_date(date_str.strip()) if 'date_str' in dir() and date_str else None

        tasks.append({
            "id": str(uuid.uuid4())[:8],
            "person": person,
            "task": task_desc.strip() if task_desc else line,
            "deadline": deadline,
            "status": "pending",
            "created_at": datetime.now().isoformat(),
            "completed_at": None
        })

    return tasks

# ─── JSON 持久化 ────────────────────────────────────────────

def load_tasks() -> list[dict]:
    if not os.path.exists(TASKS_FILE): return []
    with open(TASKS_FILE, "r", encoding="utf-8") as f:
        return json.load(f)

def save_tasks(tasks: list[dict]):
    os.makedirs(os.path.dirname(TASKS_FILE), exist_ok=True)
    with open(TASKS_FILE, "w", encoding="utf-8") as f:
        json.dump(tasks, f, ensure_ascii=False, indent=2)

def load_config() -> dict:
    if not os.path.exists(CONFIG_FILE): return {"column_order": []}
    with open(CONFIG_FILE, "r", encoding="utf-8") as f:
        return json.load(f)

def save_config(config: dict):
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(config, f, ensure_ascii=False, indent=2)

# ─── HTTP 路由 ──────────────────────────────────────────────

class TaskAgentHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=STATIC_DIR, **kwargs)

    def log_message(self, format, *args):
        print(f"[{datetime.now().strftime('%H:%M:%S')}] {args[0]}")

    def _send_json(self, data, status=200):
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(json.dumps(data, ensure_ascii=False).encode("utf-8"))

    def _read_body(self) -> dict:
        length = int(self.headers.get("Content-Length", 0))
        return json.loads(self.rfile.read(length)) if length else {}

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET,POST,PUT,DELETE,OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self):
        p = urlparse(self.path)

        if p.path == "/api/health":
            return self._send_json({"status": "ok"})

        if p.path == "/api/tasks":
            tasks = load_tasks()
            member = parse_qs(p.query).get("member", [None])[0]
            if member:
                tasks = [t for t in tasks if t["person"] == member]
            return self._send_json(tasks)

        if p.path == "/api/members":
            tasks = load_tasks()
            members = sorted(set(t["person"] for t in tasks))
            return self._send_json(members)

        if p.path == "/api/config":
            return self._send_json(load_config())

        # 静态文件

        # 静态文件
        return super().do_GET()

    def do_POST(self):
        p = urlparse(self.path)

        if p.path == "/api/tasks":
            body = self._read_body()
            text = body.get("text", "").strip()

            # 方式1: 自然语言解析
            if text:
                new_tasks = parse_task_text(text)
                if not new_tasks:
                    return self._send_json({"error": "未能解析出任务，请检查格式。\n示例: 张三在周五前完成API接口文档"}, 400)
            # 方式2: 结构化提交（person + task + deadline）
            else:
                person = body.get("person", "").strip()
                task_desc = body.get("task", "").strip()
                deadline = body.get("deadline", "").strip()
                if not person or not task_desc:
                    return self._send_json({"error": "请填写员工姓名和任务内容"}, 400)
                max_sort = max((t.get("sort_order", 0) for t in load_tasks()), default=-1) if load_tasks() else -1
                task_obj = {
                    "id": str(uuid.uuid4())[:8],
                    "person": person,
                    "task": task_desc,
                    "deadline": deadline if deadline else None,
                    "sort_order": max_sort + 1,
                    "important": body.get("important", False),
                    "progress": body.get("progress", "").strip() or None,
                    "status": "pending",
                    "created_at": datetime.now().isoformat(),
                    "completed_at": None
                }
                new_tasks = [task_obj]

            # 为新任务分配 sort_order
            all_tasks = load_tasks()
            max_sort = max((t.get("sort_order", 0) for t in all_tasks), default=-1)
            for i, nt in enumerate(new_tasks):
                if "sort_order" not in nt:
                    nt["sort_order"] = max_sort + i + 1

            tasks = load_tasks()
            tasks.extend(new_tasks)
            save_tasks(tasks)
            return self._send_json({"ok": True, "added": len(new_tasks), "tasks": new_tasks})

        if p.path == "/api/parse":
            body = self._read_body()
            text = body.get("text", "").strip()
            parsed = parse_task_text(text)
            return self._send_json({"parsed": parsed})

        return self._send_json({"error": "not found"}, 404)

    def do_PUT(self):
        p = urlparse(self.path)

        if p.path == "/api/config":
            body = self._read_body()
            config = load_config()
            if "column_order" in body:
                config["column_order"] = body["column_order"]
            save_config(config)
            return self._send_json({"ok": True})

        # 批量排序
        if p.path == "/api/tasks/reorder":
            body = self._read_body()
            items = body.get("items", [])
            tasks = load_tasks()
            for item in items:
                for t in tasks:
                    if t["id"] == item["id"]:
                        if "sort_order" in item: t["sort_order"] = item["sort_order"]
                        if "person" in item: t["person"] = item["person"]
            save_tasks(tasks)
            return self._send_json({"ok": True})

        m = re.match(r'/api/tasks/(\w+)', p.path)
        if not m:
            return self._send_json({"error": "not found"}, 404)

        task_id = m.group(1)
        body = self._read_body()
        tasks = load_tasks()

        for t in tasks:
            if t["id"] == task_id:
                if "status" in body:
                    t["status"] = body["status"]
                    t["completed_at"] = datetime.now().isoformat() if body["status"] == "completed" else None
                if "person" in body: t["person"] = body["person"]
                if "task" in body: t["task"] = body["task"]
                if "deadline" in body: t["deadline"] = body["deadline"]
                if "important" in body: t["important"] = body["important"]
                if "progress" in body: t["progress"] = body.get("progress", "").strip() or None
                save_tasks(tasks)
                return self._send_json({"ok": True, "task": t})

        return self._send_json({"error": "task not found"}, 404)

    def do_DELETE(self):
        p = urlparse(self.path)

        # 一键清空
        if p.path == "/api/tasks/clear":
            body = self._read_body()
            if body.get("password") != "sino":
                return self._send_json({"error": "密码错误"}, 403)
            save_tasks([])
            return self._send_json({"ok": True})

        m = re.match(r'/api/tasks/(\w+)', p.path)
        if not m:
            return self._send_json({"error": "not found"}, 404)

        task_id = m.group(1)
        tasks = load_tasks()
        tasks = [t for t in tasks if t["id"] != task_id]
        save_tasks(tasks)
        return self._send_json({"ok": True})

# ─── 启动入口 ───────────────────────────────────────────────

def main():
    # 确保有初始数据文件
    if not os.path.exists(TASKS_FILE):
        save_tasks([])

    server = HTTPServer(("0.0.0.0", PORT), TaskAgentHandler)
    print(f"=" * 55)
    print(f"  📋 Task Agent 任务管理智能体")
    print(f"  服务地址: http://localhost:{PORT}")
    print(f"  看板页面: http://localhost:{PORT}/index.html")
    print(f"  按 Ctrl+C 停止服务")
    print(f"=" * 55)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n服务已停止。")
        server.server_close()

if __name__ == "__main__":
    main()
