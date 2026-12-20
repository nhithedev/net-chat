# Lõi mạng phía client (Linux/WSL).  make  ->  build/netchat-core
# Dùng chung khung 12 byte, mã hóa Caesar, log khung (../../common) và cJSON (server) với server.
#   make          build build/netchat-core
#   make test     test lõi với server thật (cần DB chạy và `make` trong ../../server); ~70 giây
#   make asan     build lại với AddressSanitizer + UBSan (build-asan/) rồi chạy test
#   make clean
CC     ?= gcc
CFLAGS ?= -O2 -g
WARN   := -std=gnu11 -Wall -Wextra -Wshadow
COM    := ../../common
SRV    := ../../server
INC    := -Isrc -I$(COM) -I$(SRV)/cJSON
BUILD  := build

SRC_OBJ := $(addprefix $(BUILD)/,core.o conn.o pipe.o)
COM_OBJ := $(addprefix $(BUILD)/,frame.o cipher.o framelog.o)
OBJ     := $(SRC_OBJ) $(COM_OBJ) $(BUILD)/cJSON.o

.PHONY: all clean test asan
all: $(BUILD)/netchat-core

$(BUILD)/netchat-core: $(OBJ)
	$(CC) $(CFLAGS) $^ -pthread -lm -o $@

$(BUILD)/%.o: src/%.c | $(BUILD)
	$(CC) $(CFLAGS) $(WARN) $(INC) -MMD -c $< -o $@

$(BUILD)/%.o: $(COM)/%.c | $(BUILD)
	$(CC) $(CFLAGS) $(WARN) $(INC) -MMD -c $< -o $@

# thư viện bên thứ ba: không áp cảnh báo của mình
$(BUILD)/cJSON.o: $(SRV)/cJSON/cJSON.c | $(BUILD)
	$(CC) $(CFLAGS) -std=gnu11 -w -I$(SRV)/cJSON -c $< -o $@

$(BUILD):
	mkdir -p $@

clean:
	rm -rf build build-asan

test: $(BUILD)/netchat-core
	python3 -I tests/resume_test.py $(BUILD)/netchat-core ../../server/$(SERVER_BUILD)/netchat-server
	python3 -I tests/core_basic_test.py $(BUILD)/netchat-core ../../server/$(SERVER_BUILD)/netchat-server

SERVER_BUILD ?= build

# build riêng trong build-asan/ để không lẫn object có/không có sanitizer; server cũng build bằng asan
asan:
	$(MAKE) -C $(SRV) BUILD=build-asan CFLAGS="-O1 -g -fsanitize=address,undefined -fno-omit-frame-pointer" build-asan/netchat-server
	$(MAKE) BUILD=build-asan SERVER_BUILD=build-asan \
		CFLAGS="-O1 -g -fsanitize=address,undefined -fno-omit-frame-pointer" test

-include $(wildcard $(BUILD)/*.d)
