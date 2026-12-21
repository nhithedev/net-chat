/*
 * group.h - handler nhóm chat: GROUP_CREATE/INVITE/ACCEPT/DECLINE/KICK/LEAVE/LIST/
 *           MEMBERS/MSG_SEND/HISTORY (protocol-v2.md mục 5.5).
 * Gọi group_init() một lần lúc khởi động, sau chat_init().
 */
#ifndef GROUP_H
#define GROUP_H

void group_init(void);

#endif /* GROUP_H */
