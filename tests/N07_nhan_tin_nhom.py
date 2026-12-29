"""N7. Gửi nhận thông điệp trong nhóm chat (1 điểm) - Phạm Yến Nhi"""
from chung import *


class NhanTinNhom(ChatTest):
    def setUp(self):
        self.an, self.binh, self.chi = (self.nguoi_dung(x) for x in ("an", "binh", "chi"))
        self.gid = self.tao_nhom(self.an, self.binh, self.chi)

    def gui(self, c, text):
        return self.code(c, "GROUP_MSG_SEND", group_id=self.gid, text=text)

    def test_1(self):
        """N7.1 Một người gửi, mọi thành viên khác nhận đúng nội dung và người gửi"""
        self.assertEqual(self.gui(self.an, "Chào cả nhóm 👋"), OK)
        for c in (self.binh, self.chi):
            tin = self.event(c, "EVT_GROUP_MSG")
            self.assertEqual((tin["group_id"], tin["from"], tin["text"]), (self.gid, self.an.user, "Chào cả nhóm 👋"))

    def test_2(self):
        """N7.2 Người gửi không nhận lại tin của chính mình"""
        self.gui(self.an, "x")
        self.khong_co_event(self.an, "EVT_GROUP_MSG")

    def test_3(self):
        """N7.3 Nhiều người cùng gửi: ai cũng nhận đủ, đúng thứ tự"""
        self.gui(self.an, "một")
        self.gui(self.binh, "hai")
        self.gui(self.an, "ba")
        self.assertEqual([self.event(self.chi, "EVT_GROUP_MSG")["text"] for _ in range(3)], ["một", "hai", "ba"])

    def test_4(self):
        """N7.4 Người ngoài nhóm không gửi và không nhận được"""
        la = self.nguoi_dung("la")
        self.assertEqual(self.gui(la, "lén"), KHONG_O_TRONG_NHOM)
        self.gui(self.an, "nội bộ")
        self.event(self.binh, "EVT_GROUP_MSG")
        self.khong_co_event(la, "EVT_GROUP_MSG")

    def test_5(self):
        """N7.5 Tin rỗng hoặc quá 4000 byte bị từ chối"""
        self.assertEqual(self.gui(self.an, ""), SAI_YEU_CAU)
        self.assertEqual(self.gui(self.an, "x" * 4001), QUA_DAI)


if __name__ == "__main__":
    chay(__doc__)
