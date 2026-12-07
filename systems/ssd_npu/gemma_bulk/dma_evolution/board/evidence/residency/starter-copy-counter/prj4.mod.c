#include <linux/module.h>
#define INCLUDE_VERMAGIC
#include <linux/build-salt.h>
#include <linux/elfnote-lto.h>
#include <linux/vermagic.h>
#include <linux/compiler.h>

BUILD_SALT;
BUILD_LTO_INFO;

MODULE_INFO(vermagic, VERMAGIC_STRING);
MODULE_INFO(name, KBUILD_MODNAME);

__visible struct module __this_module
__section(".gnu.linkonce.this_module") = {
	.name = KBUILD_MODNAME,
	.init = init_module,
#ifdef CONFIG_MODULE_UNLOAD
	.exit = cleanup_module,
#endif
	.arch = MODULE_ARCH_INIT,
};

#ifdef CONFIG_RETPOLINE
MODULE_INFO(retpoline, "Y");
#endif

static const struct modversion_info ____versions[]
__used __section("__versions") = {
	{ 0xd421448b, "module_layout" },
	{ 0xa35b81d0, "compat_ptr_ioctl" },
	{ 0xa5e67668, "no_llseek" },
	{ 0xef2fa2e9, "platform_driver_unregister" },
	{ 0x7d86d47c, "__platform_driver_register" },
	{ 0xa5e078ff, "misc_register" },
	{ 0xcefb0c9f, "__mutex_init" },
	{ 0xd9a5ea54, "__init_waitqueue_head" },
	{ 0x2c2d18c3, "dev_err_probe" },
	{ 0x90cd8ccd, "dmam_alloc_attrs" },
	{ 0xbcd6abf1, "dma_set_coherent_mask" },
	{ 0x3a1057a8, "dma_set_mask" },
	{ 0xcbede558, "devm_ioremap_resource" },
	{ 0x51183737, "platform_get_resource_byname" },
	{ 0xb32e97c5, "devm_add_action" },
	{ 0x815588a6, "clk_enable" },
	{ 0x7c9a7371, "clk_prepare" },
	{ 0x56abd3cc, "devm_clk_get" },
	{ 0x84323033, "devm_kmalloc" },
	{ 0xdbdb9a59, "of_node_put" },
	{ 0x6b2ebe42, "of_parse_phandle_with_args" },
	{ 0x3ed6c4d5, "of_property_match_string" },
	{ 0xedff0f34, "platform_get_resource" },
	{ 0xa929cc16, "of_property_read_string_helper" },
	{ 0x6f4af120, "of_dma_is_coherent" },
	{ 0x2c42db8a, "of_device_is_compatible" },
	{ 0x5f2868b9, "iommu_get_domain_for_dev" },
	{ 0x556e4390, "clk_get_rate" },
	{ 0x89940875, "mutex_lock_interruptible" },
	{ 0xda84239f, "dma_alloc_attrs" },
	{ 0xc3055d20, "usleep_range_state" },
	{ 0xb43f9365, "ktime_get" },
	{ 0x61e272c9, "sha256_final" },
	{ 0x7b5b8f31, "sha256_update" },
	{ 0x50cf7585, "hex2bin" },
	{ 0x13368e29, "get_task_pid" },
	{ 0xe6b003f8, "_dev_warn" },
	{ 0x92540fbf, "finish_wait" },
	{ 0x8c26d495, "prepare_to_wait_event" },
	{ 0x1000e51, "schedule" },
	{ 0xfe487975, "init_wait_entry" },
	{ 0xf9a482f9, "msleep" },
	{ 0x1d24c881, "___ratelimit" },
	{ 0x800473f, "__cond_resched" },
	{ 0x8a301b24, "misc_deregister" },
	{ 0x12a4e128, "__arch_copy_from_user" },
	{ 0x88db9f48, "__check_object_size" },
	{ 0x1e49e99f, "cpu_hwcaps" },
	{ 0x6cbbfc54, "__arch_copy_to_user" },
	{ 0xb788fb30, "gic_pmr_sync" },
	{ 0x31909811, "cpu_hwcap_keys" },
	{ 0x14b89635, "arm64_const_caps_ready" },
	{ 0x8da6585d, "__stack_chk_fail" },
	{ 0x7f5b4fe4, "sg_free_table" },
	{ 0x87b8798d, "sg_next" },
	{ 0x9688de8b, "memstart_addr" },
	{ 0xba6ef4e3, "dma_get_sgtable_attrs" },
	{ 0x3213f038, "mutex_unlock" },
	{ 0x3eeb2322, "__wake_up" },
	{ 0x938d15a6, "put_pid" },
	{ 0x4dfa8d4b, "mutex_lock" },
	{ 0xdcb764ad, "memset" },
	{ 0x3a1e0fd5, "dma_free_attrs" },
	{ 0xb077e70a, "clk_unprepare" },
	{ 0xb6e6d99d, "clk_disable" },
	{ 0x4b0a3f52, "gic_nonsecure_priorities" },
};

MODULE_INFO(depends, "");

MODULE_ALIAS("of:N*T*Cnexus,kv260-projection4-1.0");
MODULE_ALIAS("of:N*T*Cnexus,kv260-projection4-1.0C*");

MODULE_INFO(srcversion, "93E9D81728987C0B2A8D937");
