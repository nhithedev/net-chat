"""A7. Chấp nhận / từ chối lời mời kết bạn (1 điểm) - Mai Trần Phương Anh"""
from chung import *


class TraLoiLoiMoi(ChatTest):
    def setUp(self):
        self.an, self.binh = self.nguoi_dung("an"), self.nguoi_dung("binh")
        self.assertEqual(self.code(self.an, "FRIEND_REQUEST", to=self.binh.user), OK)

    def tra_loi(self, lenh, c=None, cua=None):
        return self.code(c or self.binh, lenh, **{"from": cua or self.an.user})

    def ban_be(self, c):
        return [f["username"] for f in self.call(c, "FRIEND_LIST")["data"]["friends"]]

    def test_1(self):
        """A7.1 Chấp nhận: người mời được báo, hai bên đều có nhau trong danh sách bạn"""
        self.assertEqual(self.tra_loi("FRIEND_ACCEPT"), OK)
        self.so("username", self.event(self.an, "EVT_FRIEND_ACCEPTED")["username"], self.binh.user)
        self.so("bạn bè", self.ban_be(self.an), [self.binh.user])
        self.so("bạn bè", self.ban_be(self.binh), [self.an.user])

    def test_2(self):
        """A7.2 Từ chối: người mời được báo, hai bên không thành bạn"""
        self.assertEqual(self.tra_loi("FRIEND_REJECT"), OK)
        self.so("username", self.event(self.an, "EVT_FRIEND_REJECTED")["username"], self.binh.user)
        self.so("bạn bè", self.ban_be(self.an) + self.ban_be(self.binh), [])

    def test_3(self):
        """A7.3 Bị từ chối rồi vẫn mời lại và được chấp nhận"""
        self.tra_loi("FRIEND_REJECT")
        self.assertEqual(self.code(self.an, "FRIEND_REQUEST", to=self.binh.user), OK)
        self.assertEqual(self.tra_loi("FRIEND_ACCEPT"), OK)

    def test_4(self):
        """A7.4 Không trả lời được lời mời không tồn tại hoặc đã trả lời rồi"""
        chi = self.nguoi_dung("chi")
        self.assertEqual(self.tra_loi("FRIEND_ACCEPT", c=chi), KHONG_TIM_THAY)
        self.tra_loi("FRIEND_REJECT")
        self.assertEqual(self.tra_loi("FRIEND_ACCEPT"), KHONG_TIM_THAY)

    def test_5(self):
        """A7.5 Người gửi không tự chấp nhận lời mời của chính mình được"""
        self.assertEqual(self.tra_loi("FRIEND_ACCEPT", c=self.an, cua=self.binh.user), KHONG_TIM_THAY)
        self.so("bạn bè", self.ban_be(self.an), [])


if __name__ == "__main__":
    chay(__doc__)
