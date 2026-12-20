"""Đối chiếu log khung của server và của client (protocol-v2.md mục 9).

Dùng: python3 tools/audit/merge.py server.log client.log

Hai file dùng chung định dạng "<thời gian> conn=<n> TX|RX seq=.. ack=.. len=.. type=..",
trong đó conn là conn_id do server cấp. Với mỗi conn có ở cả hai file:
  - khung server gửi (TX) mà client không có RX cùng seq  -> LOST S->C
  - khung client gửi (TX) mà server không có RX cùng seq  -> LOST C->S
Cuối cùng in các dòng bất thường (kết thúc bằng "!!": GAP, DUP, DROP, QUEUE_FULL, CLOSE...)
của cả hai bên theo thời gian. Thoát với mã 1 nếu có khung mất.

Lưu ý: xóa log cũ trước mỗi lần chạy server, vì conn_id bắt đầu lại từ 1 mỗi lần khởi động.
"""
import re
import sys

FRAME = re.compile(r"^(\S+ \S+) conn=(\d+) (TX|RX) seq=(\d+) ack=\d+ len=\d+ type=(\S+)")


def read(path):
    """Trả (frames, alerts): frames[(conn, 'TX'|'RX', seq)] = type; alerts = [dòng '!!']."""
    frames, alerts = {}, []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.rstrip("\n")
            m = FRAME.match(line)
            if m:
                frames[(int(m[2]), m[3], int(m[4]))] = m[5]
            if line.endswith(" !!"):
                alerts.append(line)
    return frames, alerts


def lost(sender, receiver, label):
    """Khung TX của `sender` không có RX tương ứng ở `receiver` (chỉ xét conn có ở cả hai)."""
    shared = {k[0] for k in sender} & {k[0] for k in receiver}
    out = []
    for (conn, d, seq), typ in sorted(sender.items()):
        if d == "TX" and conn in shared and (conn, "RX", seq) not in receiver:
            out.append("LOST %s conn=%d seq=%d type=%s" % (label, conn, seq, typ))
    return out


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    s_frames, s_alerts = read(sys.argv[1])
    c_frames, c_alerts = read(sys.argv[2])

    missing = lost(s_frames, c_frames, "S->C") + lost(c_frames, s_frames, "C->S")
    for line in missing:
        print(line)
    for line in sorted(s_alerts + c_alerts):          # dòng bắt đầu bằng thời gian
        print(line)
    if not missing:
        print("không có khung nào mất")
    sys.exit(1 if missing else 0)


if __name__ == "__main__":
    main()
