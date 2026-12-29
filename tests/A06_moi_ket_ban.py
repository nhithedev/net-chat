"""A6. Gửi lời mời kết bạn (1 điểm) - Mai Trần Phương Anh"""
from chung import *


class MoiKetBan(ChatTest):
    def setUp(self):
        self.an, self.binh = self.nguoi_dung("an"), self.nguoi_dung("binh")

    def moi(self, tu, toi):
        return self.code(tu, "FRIEND_REQUEST", to=toi)

    def test_1(self):
        """A6.1 Người nhận đang online được báo ngay, lời mời nằm trong danh sách chờ hai bên"""
        self.assertEqual(self.moi(self.an, self.binh.user), OK)
        self.so("người gửi", self.event(self.binh, "EVT_FRIEND_REQUEST")["from"], self.an.user)
        self.so("lời mời đến", self.call(self.binh, "FRIEND_LIST")["data"]["pending_in"], [self.an.user])
        self.so("lời mời đã gửi", self.call(self.an, "FRIEND_LIST")["data"]["pending_out"], [self.binh.user])

    def test_2(self):
        """A6.2 Người nhận offline: đăng nhập lại vẫn thấy lời mời"""
        self.call(self.binh, "LOGOUT")
        self.assertEqual(self.moi(self.an, self.binh.user), OK)
        binh = self.dang_nhap_lai(self.binh.user)
        self.so("lời mời đến", self.call(binh, "FRIEND_LIST")["data"]["pending_in"], [self.an.user])

    def test_3(self):
        """A6.3 Mời trùng khi lời mời đang chờ bị từ chối"""
        self.moi(self.an, self.binh.user)
        self.assertEqual(self.moi(self.an, self.binh.user), DA_TON_TAI)

    def test_4(self):
        """A6.4 Tự mời mình hoặc mời người không tồn tại bị từ chối"""
        self.assertEqual(self.moi(self.an, self.an.user), SAI_YEU_CAU)
        self.assertEqual(self.moi(self.an, "khong_ton_tai"), KHONG_TIM_THAY)

    def test_5(self):
        """A6.5 Đã là bạn thì không mời được nữa"""
        self.ket_ban(self.an, self.binh)
        self.assertEqual(self.moi(self.an, self.binh.user), DA_TON_TAI)


if __name__ == "__main__":
    chay(__doc__)
