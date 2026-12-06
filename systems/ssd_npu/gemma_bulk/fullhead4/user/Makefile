CC ?= cc
CFLAGS ?= -O2
CFLAGS += -std=c11 -fPIC -Wall -Wextra -Werror -pthread
DRIVER_DIR ?= ../driver
HOOK_DIR ?= ../../fullhead/hook/khh2
CPPFLAGS += -I$(DRIVER_DIR) -I$(HOOK_DIR)
OUT ?= build
UAPI = $(DRIVER_DIR)/khh2.h ../../driver/khb.h

all: $(OUT)/libkhh2_user.so $(OUT)/check_small
$(OUT):
	mkdir -p $@
$(OUT)/libkhh2_user.so: khh2_user.c $(UAPI) $(HOOK_DIR)/khh2_user.h | $(OUT)
	$(CC) $(CPPFLAGS) $(CFLAGS) -shared -Wl,-soname,libkhh2_user.so $< -o $@
$(OUT)/check_small: check_small.c $(UAPI) | $(OUT)
	$(CC) $(CPPFLAGS) $(CFLAGS) $< -o $@
$(OUT)/test_khh2_user: test_khh2_user.c khh2_user.c $(UAPI) $(HOOK_DIR)/khh2_user.h | $(OUT)
	$(CC) $(CPPFLAGS) $(CFLAGS) test_khh2_user.c khh2_user.c -Wl,--wrap=open,--wrap=mmap,--wrap=ioctl,--wrap=close -o $@
$(OUT)/test_small: test_small.c check_small.c $(UAPI) | $(OUT)
	$(CC) $(CPPFLAGS) $(CFLAGS) test_small.c check_small.c -Wl,--wrap=open,--wrap=mmap,--wrap=ioctl,--wrap=close -lm -o $@
check: all $(OUT)/test_khh2_user $(OUT)/test_small
	$(OUT)/test_khh2_user
	$(OUT)/test_small
	@for fault in score3 checksum2 bytes3 beats2 xor3 flags2 tie3; do \
	  if KHH2_INJECT=$$fault $(OUT)/test_small >/dev/null; then echo "accepted $$fault"; exit 1; fi; \
	done
.PHONY: all check
