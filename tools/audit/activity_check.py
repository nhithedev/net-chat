#!/usr/bin/env python3
"""Đối chiếu log hoạt động của giao diện với mã và log của server.

Hai chế độ (bảng sự kiện duy nhất: client/src/lib/activityEvents.json):

  python3 tools/audit/activity_check.py --static
      Đọc mọi net_log(...) trong server/src/*.c. Mỗi dòng phải khớp một sự kiện trong bảng hoặc
      nằm trong "ignore"; mỗi sự kiện (trừ clientOnly) phải khớp ít nhất một dòng của server.
      Server đổi câu chữ một dòng hoạt động thì chế độ này báo ngay.

  python3 tools/audit/activity_check.py server.log activity.json
      server.log: log của server (NETCHAT_LOG), activity.json: nút "Xuất" ở thẻ "Hoạt động".
      Chỉ xét các kết nối (conn) có trong activity.json. Với mỗi dòng hoạt động của server trên
      các kết nối đó phải có đúng một mục cùng conn + sự kiện (+ msg_id nếu có), và ngược lại
      mỗi mục dir=sent phải có dòng ở server. Mục dir=received và sự kiện clientOnly không có dòng riêng, trừ sự kiện `pushed` (bị đá, tin offline: server ghi trên chính kết nối này). Dòng "ngắt kết nối" ngay sau "đăng xuất" được coi là một phần của LOGOUT.

Thoát với mã 1 nếu có thiếu/thừa.
"""
import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TABLE = ROOT / "client/src/lib/activityEvents.json"
SERVER_SRC = ROOT / "server/src"

NET_LOG = re.compile(r"net_log\(")
SPEC = re.compile(r"%[-+ #0-9.*]*(?:hh|h|ll|l|z|j|t)?([a-zA-Z%])")
TERNARY = re.compile(r'\?\s*"((?:[^"\\]|\\.)*)"\s*:\s*"((?:[^"\\]|\\.)*)"')
LINE = re.compile(r"^(?:\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d+ )?conn=(\S+) (.*)$")
# Dòng nào thì ghi msg_id để ghép đúng một-một.
KEYS = re.compile(r"msg_id=(\d+)")


def load_table():
    table = json.loads(TABLE.read_text(encoding="utf-8"))
    events = {
        name: [re.compile(p) for p in row.get("server", [])]
        for name, row in table["events"].items()
    }
    client_only = {name for name, row in table["events"].items() if row.get("clientOnly")}
    load_table.pushed = {name for name, row in table["events"].items() if row.get("pushed")}
    ignore = [re.compile(p) for p in table["ignore"]]
    return events, client_only, ignore


def classify(text, events, ignore):
    """Tên sự kiện của một dòng server; 'ignore' nếu là dòng kỹ thuật; None nếu không biết."""
    for name, patterns in events.items():
        if any(p.search(text) for p in patterns):
            return name
    if any(p.search(text) for p in ignore):
        return "ignore"
    return None


def split_call(source, start):
    """Từ vị trí sau 'net_log(' tới ')' đóng: danh sách đối số ở mức ngoài cùng (bỏ qua dấu phẩy trong chuỗi/ngoặc)."""
    args, depth, cur, i, in_str = [], 1, "", start, False
    while i < len(source):
        ch = source[i]
        if in_str:
            cur += ch
            if ch == "\\":
                i += 1
                cur += source[i]
            elif ch == '"':
                in_str = False
        elif ch == '"':
            in_str = True
            cur += ch
        elif ch in "([":
            depth += 1
            cur += ch
        elif ch in ")]":
            depth -= 1
            if depth == 0:
                args.append(cur.strip())
                return args
            cur += ch
        elif ch == "," and depth == 1:
            args.append(cur.strip())
            cur = ""
        else:
            cur += ch
        i += 1
    return args


def samples(fmt, args):
    """Chuỗi format C + đối số -> các dòng mẫu: số -> 1, chuỗi -> x, hoặc cả hai nhánh của `cond ? "a" : "b"`."""
    variants = [""]
    last = 0
    index = 0
    for m in SPEC.finditer(fmt):
        literal = fmt[last:m.start()]
        last = m.end()
        if m.group(1) == "%":
            options = ["%"]
        else:
            arg = args[index] if index < len(args) else ""
            index += 1
            ternary = TERNARY.search(arg)
            if m.group(1) in "dulizxX":
                options = ["1"]
            elif ternary:
                options = [ternary.group(1), ternary.group(2)]
            else:
                options = ["x"]
        variants = [v + literal + o for v in variants for o in options]
    return [v + fmt[last:] for v in variants]


def server_formats():
    out = []
    for path in sorted(SERVER_SRC.glob("*.c")):
        source = path.read_text(encoding="utf-8")
        for match in NET_LOG.finditer(source):
            args = split_call(source, match.end())
            if len(args) < 2 or not args[1].startswith('"'):
                continue
            # Nối các literal liền nhau ("a" "b"); phần còn lại là đối số của format.
            lits = re.match(r'((?:"(?:[^"\\]|\\.)*"\s*)+)(.*)', args[1], re.S)
            fmt = "".join(re.findall(r'"((?:[^"\\]|\\.)*)"', lits.group(1))).replace('\\"', '"').replace("\\n", "\n")
            out.append((path.name, source.count("\n", 0, match.start()) + 1, fmt, args[2:]))
    return out


def check_static():
    events, client_only, ignore = load_table()
    problems = []
    matched = Counter()
    formats = server_formats()
    for name, line, fmt, args in formats:
        for text in samples(fmt, args):
            kind = classify(text, events, ignore)
            if kind is None:
                problems.append(f"{name}:{line}: dòng server chưa có trong bảng sự kiện: {text!r}")
            elif kind != "ignore":
                matched[kind] += 1
    for event, patterns in events.items():
        if event in client_only:
            if patterns:
                problems.append(f"{event}: clientOnly nhưng có biểu thức server")
        elif matched[event] == 0:
            problems.append(f"{event}: không có dòng net_log nào của server khớp {[p.pattern for p in patterns]}")
    print(f"{len(formats)} dòng net_log, {sum(matched.values())} dòng hoạt động, {len(events)} sự kiện trong bảng")
    return problems


def check_logs(server_log, activity_json):
    events, client_only, ignore = load_table()
    pushed = load_table.pushed
    entries = json.loads(Path(activity_json).read_text(encoding="utf-8"))
    conns = {str(e["connId"]) for e in entries if e.get("connId") is not None}
    if not conns:
        return ["activity.json không có mục nào có connId"]

    def key(event, conn, text):
        found = KEYS.search(text or "")
        return (event, str(conn), found.group(1) if found else "")

    expected = Counter()
    logged_out = set()  # conn vừa "đăng xuất": dòng "ngắt kết nối" ngay sau đó là một phần của LOGOUT, không phải mất kết nối
    for raw in Path(server_log).read_text(encoding="utf-8").splitlines():
        m = LINE.match(raw)
        if not m or m.group(1) not in conns:
            continue
        event = classify(m.group(2), events, ignore)
        if event == "logout":
            logged_out.add(m.group(1))
        elif event == "disconnect" and m.group(1) in logged_out:
            logged_out.discard(m.group(1))
            continue
        if event and event != "ignore":
            expected[key(event, m.group(1), m.group(2))] += 1

    actual = Counter()
    for e in entries:
        if e["event"] in client_only or e.get("connId") is None:
            continue
        if e.get("dir") == "received" and e["event"] not in pushed:
            continue
        msg_id = (e.get("detail") or {}).get("msg_id")
        actual[(e["event"], str(e["connId"]), str(msg_id) if msg_id is not None else "")] += 1

    problems = []
    for k in sorted(expected - actual):
        problems.append(f"THIẾU ở giao diện: conn={k[1]} {k[0]} {('msg_id=' + k[2]) if k[2] else ''}".rstrip())
    for k in sorted(actual - expected):
        problems.append(f"THỪA ở giao diện (server không ghi): conn={k[1]} {k[0]} {('msg_id=' + k[2]) if k[2] else ''}".rstrip())
    print(f"{sum(expected.values())} dòng hoạt động của server trên conn {sorted(conns, key=int)}, "
          f"{sum(actual.values())} mục của giao diện")
    return problems


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")  # console Windows mặc định không in được tiếng Việt
    if argv == ["--static"]:
        problems = check_static()
    elif len(argv) == 2:
        problems = check_logs(*argv)
    else:
        print(__doc__)
        return 2
    for p in problems:
        print(p)
    print("OK" if not problems else f"{len(problems)} vấn đề")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
