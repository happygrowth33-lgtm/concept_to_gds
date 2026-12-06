ifneq ($(KERNELRELEASE),)
obj-m := khh.o
khh-y := khh_base.o
ccflags-y += -I$(src) -I$(src)/../../driver
targets += khh_base.c
quiet_cmd_khh_base = GEN     $@
      cmd_khh_base = patch -s -F 0 -o $@.tmp $(src)/../../driver/khb.c < $(src)/khh_base.patch && mv $@.tmp $@
$(obj)/khh_base.c: $(src)/../../driver/khb.c $(src)/khh_base.patch FORCE
	$(call if_changed,khh_base)
$(obj)/khh_base.o: $(obj)/khh_base.c
else
KDIR ?= /lib/modules/$(shell uname -r)/build
all:
	$(MAKE) -C $(KDIR) M=$(CURDIR) modules
clean:
	$(MAKE) -C $(KDIR) M=$(CURDIR) clean
endif
