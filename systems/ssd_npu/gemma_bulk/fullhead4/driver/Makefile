ifneq ($(KERNELRELEASE),)
obj-m := khh2.o
khh2-y := khh2_base.o
ccflags-y += -I$(src) -I$(src)/../../driver
targets += khh2_base.c
quiet_cmd_khh2_base = GEN     $@
      cmd_khh2_base = patch -s -F 0 -o $@.tmp $(src)/../../driver/khb.c < $(src)/khh2_base.patch && mv $@.tmp $@
$(obj)/khh2_base.c: $(src)/../../driver/khb.c $(src)/khh2_base.patch FORCE
	$(call if_changed,khh2_base)
$(obj)/khh2_base.o: $(obj)/khh2_base.c
else
KDIR ?= /lib/modules/$(shell uname -r)/build
all:
	$(MAKE) -C $(KDIR) M=$(CURDIR) modules
clean:
	$(MAKE) -C $(KDIR) M=$(CURDIR) clean
endif
