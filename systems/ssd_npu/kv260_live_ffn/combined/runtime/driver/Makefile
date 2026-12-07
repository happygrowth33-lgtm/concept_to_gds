ifneq ($(KERNELRELEASE),)
obj-m := pfl1.o
else
KDIR ?= /lib/modules/$(shell uname -r)/build
CC ?= cc
CFLAGS ?= -O2 -std=gnu11 -Wall -Wextra -Werror
all: module user
module:
	$(MAKE) -C $(KDIR) M=$(CURDIR) W=1 modules
user: libpfl1_user.so pfl1_quiescent
libpfl1_user.so: pfl1_user.c pfl1_user.h pfl1.h
	$(CC) $(CFLAGS) -shared -fPIC -o $@ pfl1_user.c
pfl1_quiescent: pfl1_quiescent.c pfl1.h
	$(CC) $(CFLAGS) -o $@ pfl1_quiescent.c
clean:
	$(MAKE) -C $(KDIR) M=$(CURDIR) clean
	$(RM) libpfl1_user.so pfl1_quiescent
endif
