"""N3. Tạo nhóm chat (1 điểm) - Phạm Yến Nhi"""
from chung import *


class TaoNhom(ChatTest):
    def setUp(self):
        self.an = self.nguoi_dung("an")

    def test_1(self):
        """N3.1 Tạo nhóm thành công, người tạo là chủ nhóm và là thành viên duy nhất"""
        gid = self.tao_nhom(self.an, name="Nhóm LTM")
        self.assertEqual(self.call(self.an, "GROUP_LIST")["data"]["groups"],
                         [{"group_id": gid, "name": "Nhóm LTM", "owner": self.an.user}])
        tv = self.call(self.an, "GROUP_MEMBERS", group_id=gid)["data"]["members"]
        self.so("thành viên", [m["username"] for m in tv], [self.an.user])

    def test_2(self):
        """N3.2 Nhóm được lưu trong database với vai trò chủ nhóm"""
        gid = self.tao_nhom(self.an)
        self.assertEqual(sql(f"SELECT c.type, c.name, cm.role, cm.status FROM conversations c "
                             f"JOIN conversation_members cm ON cm.conversation_id=c.id WHERE c.id={gid}"),
                         [("group", "Nhóm LTM", "owner", "active")])

    def test_3(self):
        """N3.3 Tên nhóm phải từ 1 đến 40 ký tự"""
        for name, ma in (("", SAI_YEU_CAU), ("x" * 41, SAI_YEU_CAU), ("x" * 40, OK)):
            self.assertEqual(self.code(self.an, "GROUP_CREATE", name=name), ma)

    def test_4(self):
        """N3.4 Chưa đăng nhập thì không tạo được nhóm"""
        self.assertEqual(self.code(self.ket_noi(), "GROUP_CREATE", name="x"), CHUA_DANG_NHAP)


if __name__ == "__main__":
    chay(__doc__)
