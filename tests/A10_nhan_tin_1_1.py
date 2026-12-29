"""A10. Gửi nhận tin nhắn giữa 2 người dùng (1 điểm) - Mai Trần Phương Anh"""
from chung import *


class NhanTin(ChatTest):
    def setUp(self):
        self.an, self.binh = self.nguoi_dung("an"), self.nguoi_dung("binh")
        self.ket_ban(self.an, self.binh)

    def gui(self, tu, toi, text):
        return self.call(tu, "MSG_SEND", to=toi.user, text=text)

    def test_1(self):
        """A10.1 Tin tới ngay, đúng người gửi, giữ nguyên tiếng Việt và emoji"""
        noi_dung = "Chào Bình, tiếng Việt có dấu 😀"
        r = self.gui(self.an, self.binh, noi_dung)["data"]
        self.so("delivered (đã giao)", r["delivered"], True)
        tin = self.event(self.binh, "EVT_MSG")
        self.assertEqual((tin["from"], tin["text"], tin["msg_id"]), (self.an.user, noi_dung, r["msg_id"]))

    def test_2(self):
        """A10.2 Nhắn qua lại: lịch sử hai bên giống nhau và đúng thứ tự"""
        self.gui(self.an, self.binh, "một")
        self.gui(self.binh, self.an, "hai")
        self.gui(self.an, self.binh, "ba")
        for c, kia in ((self.an, self.binh), (self.binh, self.an)):
            ls = self.call(c, "CHAT_OPEN", **{"with": kia.user})["data"]["history"]
            self.so("tin nhận được", [(m["from"], m["text"]) for m in ls],
                             [(self.an.user, "một"), (self.binh.user, "hai"), (self.an.user, "ba")])

    def test_3(self):
        """A10.3 Người thứ ba không nhận được tin"""
        chi = self.nguoi_dung("chi")
        self.gui(self.an, self.binh, "riêng tư")
        self.event(self.binh, "EVT_MSG")
        self.khong_co_event(chi, "EVT_MSG")

    def test_4(self):
        """A10.4 Tin rỗng bị từ chối; 4000 byte gửi được, 4001 byte thì không"""
        for text, ma in (("", SAI_YEU_CAU), ("x" * 4000, OK), ("x" * 4001, QUA_DAI)):
            self.assertEqual(self.code(self.an, "MSG_SEND", to=self.binh.user, text=text), ma)

    def test_5(self):
        """A10.5 Gửi cho người không tồn tại bị từ chối"""
        self.assertEqual(self.code(self.an, "MSG_SEND", to="khong_ton_tai", text="hi"), KHONG_TIM_THAY)

    def test_6(self):
        """A10.6 Dừng cuộc trò chuyện thì bên kia được báo"""
        self.call(self.an, "CHAT_OPEN", **{"with": self.binh.user})
        self.call(self.binh, "CHAT_OPEN", **{"with": self.an.user})
        self.assertEqual(self.code(self.an, "CHAT_CLOSE", **{"with": self.binh.user}), OK)
        self.so("username", self.event(self.binh, "EVT_CHAT_CLOSED")["username"], self.an.user)


if __name__ == "__main__":
    chay(__doc__)
