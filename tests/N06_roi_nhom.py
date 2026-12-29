"""N6. Rời nhóm chat (1 điểm) - Phạm Yến Nhi"""
from chung import *


class RoiNhom(ChatTest):
    def setUp(self):
        self.an, self.binh = self.nguoi_dung("an"), self.nguoi_dung("binh")
        self.gid = self.tao_nhom(self.an, self.binh)

    def roi(self, c):
        return self.code(c, "GROUP_LEAVE", group_id=self.gid)

    def test_1(self):
        """N6.1 Thành viên rời nhóm: người còn lại được báo, nhóm không còn trong danh sách"""
        self.assertEqual(self.roi(self.binh), OK)
        self.assertEqual(self.event(self.an, "EVT_GROUP_LEFT"), {"group_id": self.gid, "username": self.binh.user})
        self.so("danh sách nhóm", self.call(self.binh, "GROUP_LIST")["data"]["groups"], [])

    def test_2(self):
        """N6.2 Đã rời thì không nhắn được vào nhóm và không rời lần nữa được"""
        self.roi(self.binh)
        self.assertEqual(self.code(self.binh, "GROUP_MSG_SEND", group_id=self.gid, text="x"), KHONG_O_TRONG_NHOM)
        self.assertEqual(self.roi(self.binh), KHONG_O_TRONG_NHOM)

    def test_3(self):
        """N6.3 Chủ nhóm rời thì quyền chủ nhóm chuyển cho người vào sớm nhất"""
        chi = self.nguoi_dung("chi")
        self.ket_ban(self.an, chi)
        self.call(self.an, "GROUP_INVITE", group_id=self.gid, username=chi.user)
        self.assertEqual(self.code(chi, "GROUP_ACCEPT", group_id=self.gid), OK)
        self.assertEqual(self.roi(self.an), OK)
        self.so("chủ nhóm", self.call(chi, "GROUP_LIST")["data"]["groups"][0]["owner"], self.binh.user)

    def test_4(self):
        """N6.4 Người cuối cùng rời thì nhóm bị xóa khỏi database"""
        self.roi(self.an)
        self.assertEqual(self.roi(self.binh), OK)
        self.assertEqual(sql(f"SELECT 1 FROM conversations WHERE id={self.gid}"), [])


if __name__ == "__main__":
    chay(__doc__)
