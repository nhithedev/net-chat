"""N5. Xóa người dùng ra khỏi nhóm chat (1 điểm) - Phạm Yến Nhi"""
from chung import *


class XoaNguoi(ChatTest):
    def setUp(self):
        self.an, self.binh, self.chi = (self.nguoi_dung(x) for x in ("an", "binh", "chi"))
        self.gid = self.tao_nhom(self.an, self.binh, self.chi)

    def duoi(self, tu, user):
        return self.code(tu, "GROUP_KICK", group_id=self.gid, username=user)

    def test_1(self):
        """N5.1 Chủ nhóm xóa thành viên: người bị xóa và người còn lại đều được báo"""
        self.assertEqual(self.duoi(self.an, self.chi.user), OK)
        self.assertEqual(self.event(self.chi, "EVT_GROUP_KICKED"), {"group_id": self.gid})
        self.assertEqual(self.event(self.binh, "EVT_GROUP_LEFT"), {"group_id": self.gid, "username": self.chi.user})
        tv = self.call(self.an, "GROUP_MEMBERS", group_id=self.gid)["data"]["members"]
        self.so("thành viên", [m["username"] for m in tv], [self.an.user, self.binh.user])

    def test_2(self):
        """N5.2 Người bị xóa không gửi, không nhận, không xem được tin của nhóm nữa"""
        self.duoi(self.an, self.chi.user)
        self.assertEqual(self.code(self.chi, "GROUP_MSG_SEND", group_id=self.gid, text="x"), KHONG_O_TRONG_NHOM)
        self.assertEqual(self.code(self.chi, "GROUP_HISTORY", group_id=self.gid), KHONG_O_TRONG_NHOM)
        self.call(self.an, "GROUP_MSG_SEND", group_id=self.gid, text="sau khi xóa")
        self.so("nội dung", self.event(self.binh, "EVT_GROUP_MSG")["text"], "sau khi xóa")
        self.khong_co_event(self.chi, "EVT_GROUP_MSG")

    def test_3(self):
        """N5.3 Không phải chủ nhóm thì không xóa được ai"""
        self.assertEqual(self.duoi(self.binh, self.chi.user), KHONG_CO_QUYEN)

    def test_4(self):
        """N5.4 Xóa người không ở trong nhóm hoặc tự xóa mình bị từ chối"""
        la = self.nguoi_dung("la")
        self.assertEqual(self.duoi(self.an, la.user), KHONG_TIM_THAY)
        self.assertEqual(self.duoi(self.an, self.an.user), SAI_YEU_CAU)


if __name__ == "__main__":
    chay(__doc__)
