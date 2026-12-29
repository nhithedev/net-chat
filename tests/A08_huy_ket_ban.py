"""A8. Hủy kết bạn (1 điểm) - Mai Trần Phương Anh"""
from chung import *


class HuyKetBan(ChatTest):
    def setUp(self):
        self.an, self.binh = self.nguoi_dung("an"), self.nguoi_dung("binh")
        self.ket_ban(self.an, self.binh)

    def huy(self):
        return self.code(self.an, "FRIEND_REMOVE", username=self.binh.user)

    def test_1(self):
        """A8.1 Hủy thành công: bên kia được báo, cả hai không còn trong danh sách của nhau"""
        self.assertEqual(self.huy(), OK)
        self.so("username", self.event(self.binh, "EVT_FRIEND_REMOVED")["username"], self.an.user)
        for c in (self.an, self.binh):
            self.so("danh sách bạn", self.call(c, "FRIEND_LIST")["data"]["friends"], [])

    def test_2(self):
        """A8.2 Quan hệ bạn bè bị xóa khỏi database"""
        dem = (f"SELECT count(*) FROM friendships f JOIN users u ON u.id IN (f.user_low, f.user_high) "
               f"WHERE u.username='{self.an.user}'")
        self.so("số dòng", sql(dem), [("1",)])
        self.huy()
        self.so("số dòng", sql(dem), [("0",)])

    def test_3(self):
        """A8.3 Hủy người không phải bạn thì bị từ chối"""
        self.huy()
        self.assertEqual(self.huy(), KHONG_TIM_THAY)

    def test_4(self):
        """A8.4 Hủy rồi vẫn kết bạn lại được"""
        self.assertEqual(self.huy(), OK)
        self.assertEqual(self.code(self.an, "FRIEND_REQUEST", to=self.binh.user), OK)
        self.assertEqual(self.code(self.binh, "FRIEND_ACCEPT", **{"from": self.an.user}), OK)


if __name__ == "__main__":
    chay(__doc__)
