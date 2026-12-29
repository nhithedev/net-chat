"""N4. Thêm người dùng khác vào nhóm chat (1 điểm) - Phạm Yến Nhi"""
from chung import *


class ThemNguoi(ChatTest):
    def setUp(self):
        self.an, self.binh, self.chi = (self.nguoi_dung(x) for x in ("an", "binh", "chi"))
        self.ket_ban(self.an, self.binh)                # Chi không phải bạn của An
        self.gid = self.tao_nhom(self.an)

    def moi(self, tu, user):
        return self.code(tu, "GROUP_INVITE", group_id=self.gid, username=user)

    def thanh_vien(self):
        return [m["username"] for m in self.call(self.an, "GROUP_MEMBERS", group_id=self.gid)["data"]["members"]]

    def test_1(self):
        """N4.1 Mời và chấp nhận: người được mời vào nhóm, thành viên cũ được báo"""
        self.assertEqual(self.moi(self.an, self.binh.user), OK)
        self.so("group_id", self.event(self.binh, "EVT_GROUP_INVITE")["group_id"], self.gid)
        self.assertEqual(self.code(self.binh, "GROUP_ACCEPT", group_id=self.gid), OK)
        self.assertEqual(self.event(self.an, "EVT_GROUP_JOINED"), {"group_id": self.gid, "username": self.binh.user})
        self.so("thành viên", self.thanh_vien(), [self.an.user, self.binh.user])

    def test_2(self):
        """N4.2 Chưa chấp nhận thì chưa phải thành viên"""
        self.moi(self.an, self.binh.user)
        self.so("thành viên", self.thanh_vien(), [self.an.user])
        self.assertEqual(self.code(self.binh, "GROUP_MSG_SEND", group_id=self.gid, text="x"), KHONG_O_TRONG_NHOM)

    def test_3(self):
        """N4.3 Từ chối lời mời thì không vào nhóm, sau đó vẫn mời lại được"""
        self.moi(self.an, self.binh.user)
        self.assertEqual(self.code(self.binh, "GROUP_DECLINE", group_id=self.gid), OK)
        self.so("thành viên", self.thanh_vien(), [self.an.user])
        self.assertEqual(self.moi(self.an, self.binh.user), OK)

    def test_4(self):
        """N4.4 Mời trùng, mời người lạ hoặc người không tồn tại bị từ chối"""
        self.moi(self.an, self.binh.user)
        self.assertEqual(self.moi(self.an, self.binh.user), DA_TON_TAI)
        self.assertEqual(self.moi(self.an, self.chi.user), CHUA_KET_BAN)
        self.assertEqual(self.moi(self.an, "khong_ton_tai"), KHONG_TIM_THAY)

    def test_5(self):
        """N4.5 Người ngoài nhóm không mời được, không có lời mời thì không tự vào được"""
        self.assertEqual(self.moi(self.binh, self.an.user), KHONG_O_TRONG_NHOM)
        self.assertEqual(self.code(self.chi, "GROUP_ACCEPT", group_id=self.gid), KHONG_TIM_THAY)


if __name__ == "__main__":
    chay(__doc__)
