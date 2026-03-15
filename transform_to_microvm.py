#!/usr/bin/env python3
"""
Transform a Fedora kernel config into a microVM config for MMIO virtio devices.

Based on Firecracker's microVM kernel config approach:
https://github.com/firecracker-microvm/firecracker/blob/main/resources/guest_configs/microvm-kernel-ci-x86_64-6.1.config

Key principles:
- No loadable modules (CONFIG_MODULES=n) - everything needed is built-in
- No PCI - only MMIO virtio transport
- No physical hardware drivers (USB, sound, GPU, NIC, etc.)
- Keep: virtio MMIO, serial console, basic networking, ext4/xfs, security

Usage:
    python transform_to_microvm.py [input_config] [output_config]

    If output_config is not specified, the input file is modified in-place.
    If no arguments, defaults to 'kernel-x86_64-fedora.config' in-place.

After running, use 'make olddefconfig' on a Linux build machine to validate
and let the kernel build system resolve auto-selected dependencies.
"""

import re
import sys
from collections import OrderedDict


def matches_any(name, patterns):
    """Check if a config option name matches any of the given prefix patterns."""
    for pat in patterns:
        if name.startswith('CONFIG_' + pat):
            return True
    return False


# ============================================================================
# FORCE VALUES: These options MUST be set to specific values for microVM
# Use None to mean "not set"
# ============================================================================
FORCE_VALUES = {
    # === Virtio MMIO (the core of microVM I/O) ===
    'CONFIG_VIRTIO': 'y',
    'CONFIG_VIRTIO_MENU': 'y',
    'CONFIG_VIRTIO_MMIO': 'y',
    'CONFIG_VIRTIO_MMIO_CMDLINE_DEVICES': 'y',
    'CONFIG_VIRTIO_BLK': 'y',
    'CONFIG_VIRTIO_NET': 'y',
    'CONFIG_VIRTIO_CONSOLE': 'y',
    'CONFIG_VIRTIO_BALLOON': 'y',
    'CONFIG_VIRTIO_ANCHOR': 'y',
    'CONFIG_VIRTIO_VSOCKETS': 'y',
    'CONFIG_VIRTIO_VSOCKETS_COMMON': 'y',
    'CONFIG_HW_RANDOM_VIRTIO': 'y',
    'CONFIG_BLK_MQ_VIRTIO': 'y',
    'CONFIG_VIRTIO_INPUT': 'y',

    # === Disable PCI-based virtio (MMIO only) ===
    'CONFIG_VIRTIO_PCI': None,
    'CONFIG_VIRTIO_PCI_LEGACY': None,
    'CONFIG_VIRTIO_VDPA': None,
    'CONFIG_VIRTIO_VFIO_PCI': None,
    'CONFIG_VIRTIO_VFIO_PCI_ADMIN_LEGACY': None,

    # === KVM guest support ===
    'CONFIG_HYPERVISOR_GUEST': 'y',
    'CONFIG_KVM_GUEST': 'y',
    'CONFIG_PARAVIRT': 'y',
    'CONFIG_PARAVIRT_CLOCK': 'y',
    'CONFIG_PVH': 'y',

    # === No PCI (MMIO only) ===
    'CONFIG_PCI': None,

    # === No loadable modules ===
    'CONFIG_MODULES': None,

    # === No EFI (microVM boots directly) ===
    'CONFIG_EFI': None,

    # === No Xen (KVM only) ===
    'CONFIG_XEN': None,

    # === No USB ===
    'CONFIG_USB': None,
    'CONFIG_USB_SUPPORT': None,

    # === No sound ===
    'CONFIG_SOUND': None,
    'CONFIG_SOUND_OSS_CORE_PRECLAIM': None,

    # === No DRM/GPU ===
    'CONFIG_DRM': None,
    'CONFIG_FB': None,

    # === No wireless/BT/NFC ===
    'CONFIG_WIRELESS': None,
    'CONFIG_WLAN': None,
    'CONFIG_BT': None,
    'CONFIG_RFKILL': None,
    'CONFIG_NFC': None,

    # === No physical ethernet ===
    'CONFIG_ETHERNET': None,

    # === No I2C/SPI/GPIO/PINCTRL ===
    'CONFIG_I2C': None,
    'CONFIG_I3C': None,
    'CONFIG_SPI': None,
    'CONFIG_SPMI': None,
    'CONFIG_HSI': None,
    'CONFIG_GPIOLIB': None,
    'CONFIG_PINCTRL': None,

    # === No hardware monitoring ===
    'CONFIG_HWMON': None,

    # === No IIO/PWM ===
    'CONFIG_IIO': None,
    'CONFIG_PWM': None,

    # === No MTD/GNSS/W1/PARPORT ===
    'CONFIG_MTD': None,
    'CONFIG_GNSS': None,
    'CONFIG_W1': None,
    'CONFIG_PARPORT': None,

    # === No ATA/SCSI/MD/NVME ===
    'CONFIG_ATA': None,
    'CONFIG_SCSI': None,
    'CONFIG_MD': None,
    'CONFIG_BLK_DEV_NVME': None,

    # === No Target/iSCSI ===
    'CONFIG_TARGET_CORE': None,

    # === No media/RC ===
    'CONFIG_MEDIA_SUPPORT': None,
    'CONFIG_MEDIA_CEC_SUPPORT': None,
    'CONFIG_RC_CORE': None,

    # === No LEDs/accessibility ===
    'CONFIG_NEW_LEDS': None,
    'CONFIG_ACCESSIBILITY': None,

    # === No InfiniBand ===
    'CONFIG_INFINIBAND': None,

    # === No RTC class (keep lib) ===
    'CONFIG_RTC_CLASS': None,

    # === No EDAC ===
    'CONFIG_EDAC': None,

    # === No DMA engines ===
    'CONFIG_DMADEVICES': None,

    # === No watchdog ===
    'CONFIG_WATCHDOG': None,

    # === No thermal framework ===
    'CONFIG_THERMAL': None,

    # === No HID ===
    'CONFIG_HID': None,

    # === No regulator/power supply ===
    'CONFIG_REGULATOR': None,
    'CONFIG_POWER_SUPPLY': None,
    'CONFIG_POWER_RESET': None,

    # === No suspend/hibernate (microVM) ===
    'CONFIG_SUSPEND': None,
    'CONFIG_HIBERNATION': None,

    # === No microcode (hypervisor handles this) ===
    'CONFIG_MICROCODE': None,

    # === No kexec/crash ===
    'CONFIG_KEXEC': None,
    'CONFIG_KEXEC_FILE': None,
    'CONFIG_CRASH_DUMP': None,

    # === No CPU freq/idle (hypervisor manages) ===
    'CONFIG_CPU_FREQ': None,
    'CONFIG_CPU_IDLE': None,

    # === No SCSI_UFSHCD ===
    'CONFIG_SCSI_UFSHCD': None,

    # === No MMC/memstick ===
    'CONFIG_MMC': None,
    'CONFIG_MEMSTICK': None,

    # === No staging/greybus/comedi ===
    'CONFIG_STAGING': None,
    'CONFIG_GREYBUS': None,
    'CONFIG_COMEDI': None,

    # === No FPGA/TEE/PECI/HTE ===
    'CONFIG_FPGA': None,
    'CONFIG_TEE': None,
    'CONFIG_PECI': None,
    'CONFIG_HTE': None,

    # === No various bus/subsystems ===
    'CONFIG_REMOTEPROC': None,
    'CONFIG_SOUNDWIRE': None,
    'CONFIG_PM_DEVFREQ': None,
    'CONFIG_EXTCON': None,
    'CONFIG_IPACK_BUS': None,
    'CONFIG_RESET_CONTROLLER': None,
    'CONFIG_GENERIC_PHY': None,
    'CONFIG_POWERCAP': None,
    'CONFIG_MCB': None,
    'CONFIG_SIOX': None,
    'CONFIG_SLIMBUS': None,
    'CONFIG_INTERCONNECT': None,
    'CONFIG_COUNTER': None,
    'CONFIG_LIBNVDIMM': None,
    'CONFIG_DAX': None,
    'CONFIG_NVMEM': None,
    'CONFIG_STM': None,
    'CONFIG_INTEL_TH': None,
    'CONFIG_HWSPINLOCK': None,
    'CONFIG_UIO': None,
    'CONFIG_VFIO': None,
    # === Hyper-V / WHP guest support ===
    'CONFIG_HYPERV': 'y',
    'CONFIG_HYPERV_TIMER': 'y',
    'CONFIG_CHROME_PLATFORMS': None,
    'CONFIG_MELLANOX_PLATFORM': None,
    'CONFIG_FIELDBUS_DEV': None,
    'CONFIG_MHI_BUS': None,
    'CONFIG_MHI_BUS_EP': None,

    # === No Macintosh ===
    'CONFIG_MACINTOSH_DRIVERS': None,

    # === No ISDN/CAN/ATM/HAMRADIO ===
    'CONFIG_ISDN': None,
    'CONFIG_CAN': None,
    'CONFIG_ATM': None,
    'CONFIG_HAMRADIO': None,

    # === No PNP (needs ACPI probing of real HW) ===
    'CONFIG_PNP': None,

    # === No input keyboard/mouse/etc. ===
    'CONFIG_INPUT_KEYBOARD': None,
    'CONFIG_INPUT_MOUSE': None,
    'CONFIG_INPUT_JOYSTICK': None,
    'CONFIG_INPUT_TABLET': None,
    'CONFIG_INPUT_TOUCHSCREEN': None,
    'CONFIG_GAMEPORT': None,
    'CONFIG_SERIO': None,

    # === No VGA console (use serial) ===
    'CONFIG_VGA_CONSOLE': None,

    # === No PCCARD/EISA ===
    'CONFIG_PCCARD': None,
    'CONFIG_EISA': None,

    # === No Android ===
    'CONFIG_ANDROID_BINDER_IPC': None,

    # === No IPMI ===
    'CONFIG_IPMI_HANDLER': None,

    # === No VDPA ===
    'CONFIG_VDPA': None,

    # === No ACPI hardware specifics ===
    'CONFIG_ACPI_AC': None,
    'CONFIG_ACPI_BATTERY': None,
    'CONFIG_ACPI_BUTTON': None,
    'CONFIG_ACPI_FAN': None,
    'CONFIG_ACPI_THERMAL': None,
    'CONFIG_ACPI_DOCK': None,
    'CONFIG_ACPI_VIDEO': None,
    'CONFIG_ACPI_TOSHIBA': None,
    'CONFIG_ACPI_SBS': None,
    'CONFIG_ACPI_WMI': None,
    'CONFIG_ACPI_DPTF': None,
    'CONFIG_ACPI_NFIT': None,
    'CONFIG_ACPI_CONFIGFS': None,
    'CONFIG_ACPI_PFRUT': None,
    'CONFIG_ACPI_HED': None,
    'CONFIG_ACPI_TAD': None,
    'CONFIG_ACPI_CUSTOM_METHOD': None,
    'CONFIG_ACPI_BGRT': None,
    'CONFIG_ACPI_HOTPLUG_MEMORY': None,
    'CONFIG_ACPI_TABLE_UPGRADE': None,
    'CONFIG_ACPI_EXTLOG': None,
    'CONFIG_ACPI_IPMI': None,
    'CONFIG_ACPI_QUICKSTART': None,

    # === Keep these ON ===
    'CONFIG_SERIAL_8250': 'y',
    'CONFIG_SERIAL_8250_CONSOLE': 'y',
    'CONFIG_SERIAL_EARLYCON': 'y',
    'CONFIG_SERIAL_CORE': 'y',
    'CONFIG_SERIAL_CORE_CONSOLE': 'y',
    'CONFIG_DEVTMPFS': 'y',
    'CONFIG_DEVTMPFS_MOUNT': 'y',
    'CONFIG_BLK_DEV_INITRD': 'y',
    'CONFIG_BLOCK': 'y',
    'CONFIG_NET': 'y',
    'CONFIG_INET': 'y',
    'CONFIG_IPV6': 'y',
    'CONFIG_EXT4_FS': 'y',
    'CONFIG_CGROUPS': 'y',
    'CONFIG_NAMESPACES': 'y',
    'CONFIG_RD_GZIP': 'y',
    'CONFIG_RD_XZ': 'y',
    'CONFIG_RD_ZSTD': 'y',
    'CONFIG_VETH': 'y',
    'CONFIG_TTY': 'y',
    'CONFIG_PRINTK': 'y',
    'CONFIG_NET_CORE': 'y',
    'CONFIG_NETDEVICES': 'y',
    'CONFIG_SMP': 'y',

    # === Reduce UART count for microVM (4 is plenty) ===
    'CONFIG_SERIAL_8250_NR_UARTS': '4',
    'CONFIG_SERIAL_8250_RUNTIME_UARTS': '4',

    # === Reduce NR_CPUS for microVM (no need for 8192) ===
    'CONFIG_NR_CPUS': '128',

    # === Disable KGDB (kernel debugger, not needed in microVM) ===
    'CONFIG_KGDB': None,

    # === Disable runtime verification ===
    'CONFIG_RV': None,

    # === Disable LIVEPATCH (no modules, no live patching) ===
    'CONFIG_LIVEPATCH': None,

    # === Disable AMD/Intel IOMMU (physical hardware) ===
    'CONFIG_AMD_IOMMU': None,
    'CONFIG_INTEL_IOMMU': None,

    # === Disable AGP (legacy graphics bus) ===
    'CONFIG_AGP': None,

    # === Disable FUSION (MPT SCSI/FC) ===
    'CONFIG_FUSION': None,

    # === Disable KPROBES (kernel probes, not needed in microVM) ===
    'CONFIG_KPROBES': None,

    # === Disable PROFILING/FTRACE (not needed in microVM) ===
    'CONFIG_PROFILING': None,
    'CONFIG_FTRACE': None,

    # === Disable DEBUG_INFO (saves significant kernel size) ===
    'CONFIG_DEBUG_INFO': None,

    # === Disable debug features not needed in production microVM ===
    'CONFIG_DEBUG_LIST': None,
    'CONFIG_DEBUG_MEMORY_INIT': None,

    # === Disable software RAID (not needed for microVM) ===
    'CONFIG_BLK_DEV_MD': None,
}

# ============================================================================
# REMOVE PREFIXES: Any CONFIG_ option starting with these prefixes
# (after CONFIG_) will be REMOVED entirely from the output.
# This catches the thousands of hardware driver options.
# ============================================================================
REMOVE_PREFIXES = [
    # === Low-power wireless ===
    '6LOWPAN', '6PACK',

    # === Old NIC drivers ===
    '8139', '8390',

    # === 9P filesystem ===
    '9P_',

    # === Accessibility ===
    'A11Y_', 'ACCESSIBILITY',

    # === ADC/DAC/sensor hardware ===
    'AB8500', 'ABP060', 'ABX500',
    'AC97', 'ACENIC',
    'ACERHDF', 'ACER_', 'ACER_WMI',
    'ACQUIRE_WDT',
    'AD2S', 'AD3552', 'AD4', 'AD5', 'AD7', 'AD8', 'AD9',
    'ADA4', 'ADAPTEC', 'ADE7', 'ADF4', 'ADFS',
    'ADI_AXI', 'ADIN', 'ADIS', 'ADJD', 'ADMFM', 'ADMV',
    'ADRF', 'ADT7', 'ADUX', 'ADVANTECH', 'ADV_SWBUTTON',
    'ADXL',

    # === ATA/SATA/PATA ===
    'ATA_', 'ATA_OVER_ETH',

    # === ATM ===
    'ATM',

    # === Audio ===
    'SND_',

    # === Battery/charger/power supply ===
    'BATTERY_', 'CHARGER_', 'PDA_POWER', 'TEST_POWER',
    'POWER_SUPPLY', 'POWER_RESET',

    # === Bluetooth ===
    'BT_',

    # === CAN bus ===
    'CAN_',

    # === CAIF ===
    'CAIF',

    # === Ceph ===
    'CEPH_',

    # === Chrome/Mellanox/Surface platforms ===
    'CHROME_', 'MELLANOX_', 'SURFACE_',

    # === COMEDI/DAQ ===
    'COMEDI',

    # === Counter ===
    'COUNTER_',

    # === Crypto hardware acceleration ===
    'CRYPTO_DEV_',

    # === DAX ===
    'DAX_',

    # === DMA engine drivers ===
    'DMA_ACPI', 'ALTERA_MSGDMA', 'INTEL_IDMA64',
    'QCOM_HIDMA', 'DW_DMAC', 'SF_PDMA', 'INTEL_LDMA',

    # === DRM/GPU ===
    'DRM_', 'DRM',

    # === DVB (digital video) ===
    'DVB_',

    # === EDAC ===
    'EDAC_',

    # === EISA ===
    'EISA',

    # === Ethernet NIC drivers (all vendors) ===
    'NET_VENDOR_',

    # === Exotic filesystems ===
    'JFFS2', 'UBIFS',
    'REISERFS', 'JFS', 'GFS2', 'BTRFS', 'NILFS2', 'F2FS',
    'ISO9660', 'UDF', 'MSDOS_FS', 'VFAT', 'EXFAT', 'NTFS',
    'ORANGEFS', 'ADFS', 'AFFS', 'ECRYPT', 'HFS', 'HFSPLUS',
    'BEFS', 'BFS_FS', 'EFS_FS', 'CRAMFS', 'VXFS', 'MINIX',
    'OMFS', 'HPFS', 'QNX4', 'QNX6', 'ROMFS',
    'SYSV_FS', 'UFS_FS', 'EROFS', 'CODA', 'AFS_FS',
    'CIFS', 'SMB_SERVER', 'NFSD', 'CEPH_FS',
    'FAT_', 'ZONEFS',

    # === Fieldbus ===
    'FIELDBUS',

    # === FPGA ===
    'FPGA_',

    # === Framebuffer ===
    'FB_',

    # === GNSS ===
    'GNSS_',

    # === GPIO ===
    'GPIO_',

    # === Greybus ===
    'GREYBUS',

    # === HAMRADIO ===
    'HAMRADIO',

    # === HID drivers ===
    'HID_',

    # === HISI/HiSilicon ===
    'HISI_',

    # === HSI ===
    'HSI_',

    # === HTE ===
    'HTE_',

    # === HWMON/sensors ===
    'HWMON', 'SENSORS_',

    # === I2C ===
    'I2C_',

    # === I3C ===
    'I3C_',

    # === IEEE 802.15.4 ===
    'IEEE802154',

    # === IIO ===
    'IIO_',

    # === InfiniBand ===
    'INFINIBAND_',

    # === Input device drivers ===
    'INPUT_KEYBOARD', 'INPUT_MOUSE', 'INPUT_JOYSTICK',
    'INPUT_TABLET', 'INPUT_TOUCHSCREEN',
    'INPUT_AD714', 'INPUT_E3X0', 'INPUT_PCSPKR',
    'INPUT_ATLAS', 'INPUT_ATI_REMOTE', 'INPUT_KEYSPAN',
    'INPUT_POWERMATE', 'INPUT_YEALINK', 'INPUT_CM109',
    'INPUT_UINPUT', 'INPUT_ADXL', 'INPUT_CMA3000',
    'INPUT_VIVALDI', 'INPUT_SOC_BUTTON',
    'RMI4_',

    # === IPACK ===
    'IPACK_',

    # === IPMI ===
    'IPMI_',

    # === ISDN ===
    'ISDN_',

    # === iSCSI ===
    'ISCSI_',

    # === LED ===
    'LEDS_', 'LED_',

    # === LIBNVDIMM ===
    'LIBNVDIMM_',

    # === MCB ===
    'MCB_',

    # === MCTP ===
    'MCTP',

    # === MCHP/Microchip ===
    'MCHP_',

    # === Media ===
    'MEDIA_', 'VIDEO_',

    # === Memstick ===
    'MEMSTICK_',

    # === MFD ===
    'MFD_',

    # === MHI ===
    'MHI_',

    # === MMC ===
    'MMC_',

    # === MTD ===
    'MTD_',

    # === NFC ===
    'NFC_',

    # === NLS codepages (keep only default/UTF-8) ===
    'NLS_CODEPAGE_', 'NLS_ISO8859_',
    'NLS_KOI8_', 'NLS_MAC_',

    # === NVDIMM/NVME/NVMEM ===
    'NVME_', 'NVMEM_',

    # === Parport ===
    'PARPORT_',

    # === PCI drivers ===
    'PCI_', 'PCIE_', 'PCIEPORTBUS', 'HOTPLUG_PCI',
    'PCI_STUB', 'PCI_IOV',
    'PCIEAER', 'PCIEASPM',
    'ACPI_PCI_SLOT',

    # === PCMCIA ===
    'PCCARD', 'PCMCIA',

    # === PECI ===
    'PECI_',

    # === PHY drivers ===
    'PHY_',

    # === PINCTRL ===
    'PINCTRL_',

    # === Platform drivers ===
    'ASUS_', 'DELL_', 'HP_', 'SAMSUNG_Q10', 'SAMSUNG_LAPTOP',
    'TOSHIBA_', 'FUJITSU_', 'GPD_', 'TOPSTAR_', 'WINMATE_',
    'WIRELESS_HOTKEY', 'YOGABOOK', 'YT2_1380',
    'X86_PLATFORM_DRIVERS_DELL', 'X86_PLATFORM_DRIVERS_HP',
    'X86_PLATFORM_DRIVERS_INTEL',
    'INTEL_SAR_', 'INTEL_UNCORE_FREQ', 'INTEL_PUNIT_',
    'INTEL_RST', 'INTEL_SMARTCONNECT', 'INTEL_SCU_',
    'INTEL_POWERCLAMP', 'INTEL_TCC_', 'INTEL_HFI_',
    'INTEL_TURBO_MAX_3', 'INTEL_ISH_', 'INTEL_PMC_CORE',
    'INTEL_SPEED_SELECT', 'INTEL_ATOMISP2_PM',
    'INTEL_SDSI', 'INTEL_IFS',

    # === Regulator ===
    'REGULATOR_',

    # === Remoteproc/RPMsg ===
    'REMOTEPROC_', 'RPMSG_',

    # === RESET controller ===
    'RESET_',

    # === RC (remote control) ===
    'RC_',

    # === RTC ===
    'RTC_DRV_', 'RTC_CLASS', 'RTC_INTF_',

    # === SCSI hardware drivers ===
    'SCSI_', 'BLK_DEV_SD', 'BLK_DEV_SR', 'CHR_DEV_ST',
    'CHR_DEV_SG', 'CHR_DEV_SCH', 'RAID_ATTRS',

    # === PCI serial (not needed, microVM uses MMIO serial) ===
    'SERIAL_8250_PCI', 'SERIAL_8250_LPSS', 'SERIAL_8250_MID',
    'SERIAL_8250_DW', 'SERIAL_8250_EXAR', 'SERIAL_8250_DFL',
    'SERIAL_8250_PCI1XXXX', 'SERIAL_8250_PERICOM',
    'SERIAL_8250_CS',

    # === SERIO PS/2 PCI ===
    'SERIO_PCIPS2', 'SERIO_RAW', 'SERIO_ALTERA_PS2',
    'SERIO_LIBPS2', 'SERIO_I8042',

    # === SIOX ===
    'SIOX_',

    # === SLIMbus ===
    'SLIMBUS_',

    # === SOC drivers ===
    'SOC_',

    # === Soundwire ===
    'SOUNDWIRE_',

    # === SPI ===
    'SPI_',

    # === SPMI ===
    'SPMI_',

    # === SSB/BCMA ===
    'SSB', 'BCMA',

    # === Staging ===
    'STAGING_',

    # === STM ===
    'STM_',

    # === STMMAC (NIC) ===
    'STMMAC_',

    # === TEE ===
    'TEE_',

    # === Thermal hardware ===
    'THERMAL_', 'X86_PKG_TEMP', 'X86_THERMAL_VECTOR',
    'INTEL_POWERCLAMP',
    'INT340X_THERMAL',

    # === USB drivers ===
    'USB_', 'TYPEC', 'USB_ROLE_',

    # === W1 (1-wire) ===
    'W1_',

    # === Watchdog hardware ===
    'WATCHDOG_', 'ACQUIRE_WDT', 'ADVANTECH_WDT',
    'EBC_C384_WDT', 'EXAR_WDT', 'F71808E_WDT',
    'SBC_FITPC2', 'EUROTECH_WDT', 'IB700_WDT',
    'IBMASR', 'WAFER_WDT', 'IT8712F_WDT', 'IT87_WDT',
    'SC1200_WDT', 'PC87413_WDT', '60XX_WDT', 'CPU5_WDT',
    'SMSC_SCH311X', 'SMSC37B787', 'TQMX86_WDT',
    'W83627HF_WDT', 'W83877F_WDT', 'W83977F_WDT',
    'MACHZ_WDT', 'SBC_EPX', 'NI903X_WDT', 'NIC7018_WDT',
    'WDAT_WDT', 'XILINX_WATCHDOG', 'CADENCE_WATCHDOG',
    'DW_WATCHDOG', 'MAX63XX_WATCHDOG', 'SOFT_WATCHDOG',
    'ZIIRAVE_WATCHDOG', 'ADVANTECH_EC_WDT',
    'SP5100_TCO', 'MLX_WDT', 'iTCO_',

    # === WWAN ===
    'WWAN',

    # === XEN ===
    'XEN_', 'XENFS',

    # === ACRN ===
    'ACRN_',

    # === Hyper-V (keep HYPERV/HYPERV_TIMER for WHP, remove other HYPERV_ sub-drivers) ===
    'HYPERV_BALLOON', 'HYPERV_KEYBOARD', 'HYPERV_NET', 'HYPERV_STORAGE',
    'HYPERV_UTILS', 'HYPERV_VSOCKETS', 'HYPERV_TESTING',

    # === Old partition types ===
    'ACORN_PARTITION', 'AIX_PARTITION', 'OSF_PARTITION',
    'AMIGA_PARTITION', 'ATARI_PARTITION', 'MAC_PARTITION',
    'LDM_PARTITION', 'SGI_PARTITION', 'ULTRIX_PARTITION',
    'SUN_PARTITION', 'KARMA_PARTITION', 'SYSV68_PARTITION',

    # === ACPI hardware-specific ===
    'ACPI_APEI_', 'ACPI_CMPC', 'ACPI_ALS',
    'ACPI_PLATFORM_PROFILE',
    'ACPI_I2C_OPREGION',

    # === EDD ===
    'EDD',

    # === EFI ===
    'EFI_',

    # === BPF LIRC (IR remote, not needed) ===
    'BPF_LIRC',

    # === Misc hardware ===
    'DUMMY_IRQ', 'ENCLOSURE_SERVICES', 'SRAM',
    'XILINX_', 'C2PORT', 'EEPROM_',
    'ECHO', 'UACCE', 'PVPANIC', 'MWAVE', 'NVRAM',
    'HPET', 'HANGCHECK_TIMER', 'TCG_TPM', 'TELCLOCK',
    'AUXDISPLAY', 'IMG_ASCII_LCD', 'CHARLCD',
    'GOOGLE_FIRMWARE', 'FW_CFG_SYSFS', 'SYSFB_SIMPLEFB',
    'DMI_SYSFS', 'DMIID',

    # === Block device hardware ===
    'BLK_DEV_FD', 'BLK_DEV_DRBD', 'BLK_DEV_NBD',
    'BLK_DEV_RBD', 'BLK_DEV_UBLK', 'CDROM_PKTCDVD',
    'ATA_OVER_ETH', 'BLK_DEV_NULL_BLK',
    'BLK_DEV_PCIESSD',

    # === Network stuff not needed in microVM ===
    'BONDING', 'DUMMY', 'WIREGUARD', 'EQUALIZER',
    'NET_TEAM', 'MACVLAN', 'MACVTAP', 'IPVLAN',
    'VXLAN', 'GENEVE', 'BAREUDP', 'GTP',
    'AMT', 'MACSEC', 'NETCONSOLE', 'NLMON', 'NET_VRF',
    'PPP', 'SLIP', 'NET_SB1000',
    'PHYLIB', 'PSE_CONTROLLER', 'MDIO_',
    'FUJITSU_ES', 'NETDEVSIM',
    'NET_DSA', 'OPENVSWITCH', 'BATMAN',
    'HSR', 'NET_NSH', 'MPLS_ROUTING', 'NET_MPLS_GSO',
    'TIPC', 'RDS', 'L2TP', 'X25', 'LAPB', 'PHONET',
    'NET_9P', 'AF_RXRPC', 'AF_KCM',
    'QRTR', 'NET_NCSI', 'PSAMPLE', 'NET_IFE',
    'CEPH_LIB',
    'NET_SCH_HTB', 'NET_SCH_HFSC', 'NET_SCH_PRIO',
    'NET_SCH_MULTIQ', 'NET_SCH_RED', 'NET_SCH_SFB',
    'NET_SCH_SFQ', 'NET_SCH_TEQL', 'NET_SCH_TBF',
    'NET_SCH_CBS', 'NET_SCH_ETF', 'NET_SCH_TAPRIO',
    'NET_SCH_GRED', 'NET_SCH_NETEM', 'NET_SCH_DRR',
    'NET_SCH_MQPRIO', 'NET_SCH_SKBPRIO', 'NET_SCH_CHOKE',
    'NET_SCH_QFQ', 'NET_SCH_CODEL', 'NET_SCH_FQ_CODEL',
    'NET_SCH_CAKE', 'NET_SCH_FQ', 'NET_SCH_HHF',
    'NET_SCH_PIE', 'NET_SCH_INGRESS', 'NET_SCH_PLUG',
    'NET_SCH_ETS', 'NET_SCH_DEFAULT',
    'NET_CLS_BASIC', 'NET_CLS_ROUTE4', 'NET_CLS_FW',
    'NET_CLS_U32', 'NET_CLS_FLOW', 'NET_CLS_CGROUP',
    'NET_CLS_BPF', 'NET_CLS_FLOWER', 'NET_CLS_MATCHALL',
    'NET_EMATCH_CMP', 'NET_EMATCH_NBYTE', 'NET_EMATCH_U32',
    'NET_EMATCH_META', 'NET_EMATCH_TEXT', 'NET_EMATCH_IPT',
    'NET_ACT_', 'NET_TC_SKB_EXT',
    'DCB', 'IP_VS', 'IP_SET',
    'IP_DCCP', 'IP_SCTP',
    'VLAN_8021Q', 'LLC2', 'ATALK',
    'TLS',

    # === Specific vendor NIC configs ===
    'YELLOWFIN', 'ADAPTEC_STARFIRE',

    # === ACPI stuff not needed ===
    'ACPI_APEI', 'ACPI_WMI', 'ACPI_CMPC', 'ACPI_ALS',
    'ACPI_I2C_OPREGION', 'ACPI_PLATFORM_PROFILE',

    # === X86 platform devices ===
    'X86_PLATFORM_DEVICES',

    # === Crypto HW ===
    'CRYPTO_HW',

    # === VFIO ===
    'VFIO_',

    # === UIO ===
    'UIO_',

    # === Misc ===
    'VMGENID', 'SYSGENID',
    'CONNECTOR', 'PROC_EVENTS',
    'FIRMWARE_MEMMAP',
    'PNP', 'PNPACPI',
    'OF_',

    # === iSCSI ===
    'ISCSI_',

    # === SCSI DH ===
    'SCSI_DH',

    # === Macintosh ===
    'MACINTOSH_',

    # === TUN (not needed, using veth/virtio) ===
    'TUN',

    # === Specific NIC/PHY drivers that appear at top-level ===
    'ACENIC', 'ADIN', 'ALTERA', 'AMAZON_', 'AMD_PHY',
    'AMD_XGBE', 'AQUANTIA', 'ARCNET', 'AT803X',
    'ATH', 'ATMEL', 'AX88', 'B43', 'B44',
    'BCM', 'BE2NET', 'BNA', 'BRCM', 'BROADCOM_PHY',
    'CASSINI', 'CHELSIO', 'CICADA_PHY', 'CX_ECAT',
    'DAVICOM', 'DP83', 'E100', 'E1000', 'ENA_ETHERNET',
    'ENC28J60', 'ENIC', 'ETHOC', 'FEALNX', 'FM10K',
    'FORCEDETH', 'FTGMAC100', 'FTMAC100',
    'GVE', 'HAMACHI', 'HNS', 'HP100',
    'I40E', 'I40EVF', 'IAVF', 'ICE',
    'ICH_PHUB', 'ICPLUS_PHY', 'IDPF',
    'IGBVF', 'IGB', 'IGC',
    'IONIC', 'IXGB', 'IXGBE', 'IXGBEVF',
    'JME', 'KSZA', 'KSZ',
    'LIQUIDIO', 'LSI_ET1011C',
    'LXT_PHY', 'MARVELL_', 'MARVELL_10G',
    'MDIO', 'MICREL_PHY', 'MICROCHIP_',
    'MLX4', 'MLX5', 'MLXFW', 'MLXSW',
    'MT7', 'MYRI10GE',
    'NATIONAL_PHY', 'NATSEMI',
    'NET_TULIP', 'NFETH',
    'NFP', 'NIU', 'OCTEON',
    'PRESTERA', 'QCOM_', 'QED', 'QEDE',
    'QLG', 'QLA3XXX',
    'REALTEK_PHY', 'ROCKER', 'RXRPC',
    'S2IO', 'SAMSUNG_', 'SFC',
    'SKGE', 'SKY2', 'SMSC_PHY',
    'SPIDER_NET', 'STMICRO',
    'SUNDANCE', 'SUNGEM', 'SUNHME',
    'TEHUTI', 'THUNDERBOLT',
    'TI_CPSW', 'TLAN',
    'TULIP', 'TYPHOON',
    'VIA_', 'VITESSE',
    'VMXNET3', 'VORTEX',
    'WIZNET', 'WL',

    # === WLAN drivers ===
    'WLAN_', 'CFG80211', 'MAC80211',
    'IEEE80211',
    'IWL', 'IWLWIFI', 'IWLDVM', 'IWLMVM',
    'RTL_CARDS', 'RTL8', 'RT2', 'RTW',
    'BRCMFMAC', 'BRCMSMAC',
    'ATH9K', 'ATH10K', 'ATH11K', 'ATH12K',
    'MT76', 'MEDIATEK',

    # === Android ===
    'ANDROID_',

    # === Interconnect ===
    'INTERCONNECT_',

    # === PMIC ===
    'PMIC_',

    # === XPOWER ===
    'XPOWER_',

    # === Various other hardware ===
    'ZD1211RW', 'ZEROPLUS', 'ZOPT2201', 'ZPA2326',
    'ZRAM',  # Not needed in microVM typically
    'XO15_EBOOK', 'X9250',
    'SENSORS_HDAPS',
    'ACRN_',

    # ===================================================================
    # TODO 1: Legacy/physical hardware removal
    # ===================================================================

    # === AGP (legacy graphics bus) ===
    'AGP',

    # === SCSI/RAID hardware adapters ===
    'AIC7', 'AIC79', 'MEGARAID', 'BLK_DEV_3W',

    # === SATA hardware controllers ===
    'SATA_',

    # === FUSION (MPT SCSI/Fibre Channel) ===
    'FUSION',

    # === Input hardware (PS/2, keyboards, mice, touchscreens) ===
    'MOUSE_', 'KEYBOARD_', 'JOYSTICK_',
    'TOUCHSCREEN',

    # === Block device hardware ===
    'BLK_DEV_SX8', 'BLK_DEV_RNBD', 'BLK_DEV_RUST_NULL',
    'BLK_DEV_PMEM', 'BLK_DEV_ZONED', 'BLK_DEV_IO_TRACE',

    # === CardBus/PCMCIA ===
    'CARDBUS', 'YENTA',

    # === Network hardware (not virtio) ===
    'NET_FC', 'HIPPI', 'FDDI', 'AX25', 'DECNET',
    'BNX2X', 'BNXT', 'QLCNIC', 'DE2104',
    'TIGON3', 'NCSI_',

    # === Misc legacy hardware ===
    'PROVIDE_OHCI', 'APPLE_PROPERTIES', 'MAC_EMUMOUSEBTN',
    'CEC_', 'CARL9170', 'LOGO', 'LP_CONSOLE',
    'RAPIDIO', 'NOUVEAU', 'NVDIMM',
    'CHROMEOS', 'CXL', 'DTPM', 'DLM',
    'RSI_', 'CFAG', 'KS0108',
    'FRAMEBUFFER', 'BACKLIGHT', 'VGA_',
    'IRQ_REMAP', 'HIDRAW',

    # === IOMMU hardware (physical, not virtio) ===
    'AMD_IOMMU', 'INTEL_IOMMU',

    # === AMD/Intel hardware-specific ===
    'AMD_MEM_ENCRYPT', 'AMD_MP2', 'AMD_WBRF',
    'INTEL_IDXD', 'INTEL_SOC_PMIC',
    'INTEL_TDX', 'INTEL_TXT',
    'X86_SGX', 'HSA_AMD',

    # === Xen frontend (KVM only) ===
    'HVC_XEN',

    # === Force feedback gaming drivers ===
    'DRAGONRISE_FF', 'GREENASIA_FF', 'HOLTEK_FF',
    'LOGIG940_FF', 'LOGIRUMBLEPAD2_FF', 'LOGITECH_FF', 'LOGIWHEELS_FF',
    'NINTENDO_FF', 'NVIDIA_SHIELD_FF', 'PANTHERLORD_FF',
    'PLAYSTATION_FF', 'SMARTJOYPLUS_FF', 'SONY_FF', 'STEAM_FF',
    'THRUSTMASTER_FF',

    # === Platform-specific PMIC/WMI ===
    'BXT_WC_PMIC', 'BYTCRC_PMIC', 'CHTCRC_PMIC', 'CHT_DC_TI', 'CHT_WC_PMIC',
    'THINKPAD_ACPI', 'SONYPI',

    # === Wireless extensions/drivers ===
    'WIL6210', 'WILINK', 'WIRELESS_EXT',

    # === Misc platform/hardware ===
    'REALTEK_AUTOPM', 'MACB_USE_HWSTAMP',
    'IOSF_MBI', 'PACKING', 'INPUT_LEDS',
    'CIO2_BRIDGE',

    # === Legacy partition types (keep only MSDOS/GPT) ===
    'SOLARIS_X86', 'BSD_DISKLABEL', 'UNIXWARE_DISKLABEL',

    # ===================================================================
    # TODO 2: Strip excessive crypto (keep AES, SHA, GCM, HMAC, RSA, etc.)
    # ===================================================================
    'CRYPTO_BLOWFISH', 'CRYPTO_CAMELLIA',
    'CRYPTO_CAST5', 'CRYPTO_CAST6',
    'CRYPTO_SERPENT', 'CRYPTO_TWOFISH',
    'CRYPTO_ANSI_CPRNG', 'CRYPTO_FCRYPT',
    'CRYPTO_RMD160', 'CRYPTO_STREEBOG',
    'CRYPTO_WP512', 'CRYPTO_VMAC', 'CRYPTO_XCBC',
    'CRYPTO_MD4', 'CRYPTO_MICHAEL_MIC', 'CRYPTO_PCBC',
    'CRYPTO_842', 'CRYPTO_ADIANTUM',
    'CRYPTO_DES3_EDE', 'CRYPTO_DES',
    'CRYPTO_HCTR2', 'CRYPTO_KEYWRAP', 'CRYPTO_LRW',
    'CRYPTO_ECRDSA', 'CRYPTO_CURVE25519', 'CRYPTO_NHPOLY',
    'CRYPTO_TEST', 'CRYPTO_FIPS', 'CRYPTO_PCRYPT',
    'CRYPTO_ESSIV', 'CRYPTO_AEGIS',

    # ===================================================================
    # TODO 3: Remove debug/profiling/testing options
    # ===================================================================
    'KUNIT', 'UBSAN', 'KFENCE',
    'LATENCYTOP', 'SCHEDSTATS',
    'RUNTIME_TESTING', 'UAPI_HEADER_TEST',
    'ATOMIC64_SELFTEST', 'X86_DECODER_SELFTEST',
    'HEADERS_INSTALL', 'BOOT_PRINTK_DELAY',
    'BOOTTIME_TRACING',
    'RV_MON_', 'RV_REACT_', 'RV_REACTORS', 'RV=',
    'KGDB_', 'KDB_',
    'PROVE_', 'CRC16_KUNIT', 'CRC_KUNIT',
    'EXT4_KUNIT', 'MPTCP_KUNIT', 'MEMCPY_SLOW_KUNIT',
    'SCHED_STACK_END', 'SCHED_DEBUG',
    'PM_DEBUG', 'PM_TEST_', 'PM_TRACE',
    'BLK_DEBUG_FS', 'DM_DEBUG',
    'DEBUG_SHIRQ', 'DEBUG_STACKOVERFLOW',
    'DEBUG_WX', 'DEBUG_BOOT_PARAMS',
    'DEBUG_SECTION_MISMATCH', 'SECTION_MISMATCH',
    'FPROBE', 'OSNOISE_TRACER', 'HWLAT_TRACER', 'TIMERLAT_TRACER',
    'X86_CPA_STATISTICS',

    # ===================================================================
    # TODO 4: Remove XFS and BCACHEFS (keep EXT4 + SquashFS only)
    # ===================================================================
    'XFS',
    'BCACHEFS',

    # ===================================================================
    # HW_RANDOM hardware drivers (keep only VIRTIO)
    # ===================================================================
    'HW_RANDOM_AMD', 'HW_RANDOM_INTEL', 'HW_RANDOM_VIA',
    'HW_RANDOM_TPM', 'HW_RANDOM_ARM', 'HW_RANDOM_TIMERIOMEM',
    'HW_RANDOM_XIPHERA', 'HW_RANDOM_BA431', 'HW_RANDOM_CCTRNG',

    # ===================================================================
    # Test infrastructure (not needed in production microVM)
    # ===================================================================
    'TEST_',

    # ===================================================================
    # Straggler KUNIT tests not caught by 'KUNIT' prefix
    # ===================================================================
    'DM_KUNIT', 'FIREWIRE_KUNIT', 'USB4_KUNIT',

    # ===================================================================
    # KGDB serial (caught by KGDB FORCE but not serial variant)
    # ===================================================================
    'SERIAL_KGDB',

    # ===================================================================
    # Tracing/profiling infrastructure (not needed in microVM)
    # ===================================================================
    'FUNCTION_PROFILER', 'FUNCTION_TRACER', 'FUNCTION_GRAPH',
    'DYNAMIC_FTRACE', 'FTRACE_MCOUNT', 'FTRACE_SYSCALLS',
    'KPROBE_EVENTS', 'KPROBES_ON_FTRACE', 'KRETPROBES',
    'STACK_TRACER', 'TRACER_MAX_TRACE', 'TRACER_SNAPSHOT',
    'RING_BUFFER_BENCHMARK', 'TRACING_MAP',
    'SYNTH_EVENTS', 'HIST_TRIGGERS', 'TRACE_EVENT_INJECT',
    'BLK_DEV_IO_TRACE',

    # ===================================================================
    # DEBUG options that add size or overhead
    # ===================================================================
    'DEBUG_INFO_BTF', 'DEBUG_INFO_DWARF', 'DEBUG_INFO_COMPRESSED',
    'DEBUG_INFO_SPLIT', 'DEBUG_INFO_REDUCED',
    'DEBUG_BUGVERBOSE', 'DEBUG_FS',
]

# ============================================================================
# KEEP AS BUILTIN: =m options matching these prefixes will become =y
# (after CONFIG_ prefix). If an =m option does NOT match any of these,
# it will be removed from the config entirely.
# ============================================================================
KEEP_BUILTIN_PREFIXES = [
    # === Virtio (should be caught by FORCE_VALUES but just in case) ===
    'VIRTIO',

    # === Networking core ===
    'NET_FAILOVER', 'FAILOVER',
    'NF_', 'NETFILTER',
    'IP_NF_', 'IP6_NF_',
    'BRIDGE', 'STP', 'LLC',
    'VSOCKETS', 'VIRTIO_VSOCKETS',
    'BPFILTER',
    'PACKET', 'UNIX',
    'NETWORK_SECMARK', 'DNS_RESOLVER',
    'MPTCP', 'INET_MPTCP',
    'XFRM', 'NETLABEL',
    'NET_PTP', 'PTP_', 'PPS',
    'ETHTOOL_',
    'INET_DIAG', 'INET_TCP_DIAG',
    'TCP_CONG', 'TCP_MD5SIG',

    # === Filesystems (EXT4 + SquashFS only, XFS removed) ===
    'EXT4', 'JBD2', 'FS_MBCACHE',
    'SQUASHFS',
    'OVERLAY',
    'NFS_', 'PNFS_', 'SUNRPC', 'LOCKD', 'GRACE_',
    'NLS_DEFAULT', 'NLS_ASCII', 'NLS_UTF8',
    'AUTOFS', 'FUSE_FS',  # Keep FUSE for flexibility
    'PSTORE',
    'FSCACHE',

    # === Block layer ===
    'BLK_', 'IOSCHED', 'MQ_IOSCHED', 'BFQ',
    'PARTITION_',

    # === Crypto (software only) ===
    'CRYPTO_',

    # === Security ===
    'SECURITY', 'SELINUX', 'KEYS', 'ENCRYPTED_KEYS',
    'INTEGRITY',
    'ASYMMETRIC_', 'X509_', 'PKCS',
    'SYSTEM_TRUSTED', 'SYSTEM_BLACKLIST',

    # === BPF ===
    'BPF',

    # === Serial ===
    'SERIAL_',

    # === Exec formats ===
    'BINFMT_', 'COREDUMP',

    # === Decompression ===
    'DECOMPRESS_', 'RD_',
    'ZLIB_', 'LZO_', 'LZ4_', 'ZSTD_', 'XZ_DEC',

    # === CRC/checksums ===
    'CRC', 'LIBCRC', 'XXHASH',

    # === Cgroup/namespace related ===
    'CGROUP_',

    # === Various system features that should be built-in ===
    'HW_RANDOM',
    'DEVMEM', 'RANDOM_',
    'VIRT_DRIVERS',
    'ACPI_PROCESSOR', 'ACPI_CPPC', 'ACPI_PCC', 'ACPI_CONTAINER',
    'ACPI_CPU_FREQ',
    'PTP_1588',
    'FW_LOADER',

    # === Net sched basics ===
    'NET_SCHED', 'NET_SCH_FIFO', 'NET_CLS_ACT',
    'NET_CLS',
    'NET_EMATCH',

    # === Performance / profiling ===
    'PERF_',
]


def main():
    if len(sys.argv) < 2:
        input_file = 'kernel-x86_64-fedora.config'
        output_file = input_file
    elif len(sys.argv) == 2:
        input_file = sys.argv[1]
        output_file = input_file
    else:
        input_file = sys.argv[1]
        output_file = sys.argv[2]

    with open(input_file, 'r') as f:
        lines = f.readlines()

    output_lines = []
    removed_count = 0
    modified_count = 0
    kept_count = 0
    seen_force_keys = set()

    for line in lines:
        line = line.rstrip('\n').rstrip('\r')

        # Extract config option name
        config_name = None
        config_value = None

        m = re.match(r'^(CONFIG_\w+)=(.+)$', line)
        if m:
            config_name = m.group(1)
            config_value = m.group(2)
        else:
            m = re.match(r'^# (CONFIG_\w+) is not set$', line)
            if m:
                config_name = m.group(1)
                config_value = None  # "not set"

        # Non-config lines (comments, headers, blank) - keep as-is
        if config_name is None:
            output_lines.append(line)
            continue

        # 1. Check FORCE_VALUES first (highest priority)
        if config_name in FORCE_VALUES:
            seen_force_keys.add(config_name)
            forced = FORCE_VALUES[config_name]
            if forced is None:
                output_lines.append(f'# {config_name} is not set')
            else:
                output_lines.append(f'{config_name}={forced}')
            if config_value != forced:
                modified_count += 1
            else:
                kept_count += 1
            continue

        # 2. Check REMOVE_PREFIXES (remove entire line)
        if matches_any(config_name, REMOVE_PREFIXES):
            removed_count += 1
            continue  # Skip this line entirely

        # 3. Handle =m options (module -> builtin or remove)
        if config_value == 'm':
            if matches_any(config_name, KEEP_BUILTIN_PREFIXES):
                output_lines.append(f'{config_name}=y')
                modified_count += 1
            else:
                # Unknown module - remove it (microVM doesn't need random modules)
                removed_count += 1
            continue

        # 4. Handle "not set" options
        if config_value is None:
            # Remove "not set" lines for hardware we don't care about
            if matches_any(config_name, REMOVE_PREFIXES):
                removed_count += 1
                continue
            output_lines.append(line)
            kept_count += 1
            continue

        # 5. Default: keep the option as-is (=y, =number, ="string")
        output_lines.append(line)
        kept_count += 1

    # Append any FORCE_VALUES entries that weren't in the original config
    missing_entries = []
    for key, val in FORCE_VALUES.items():
        if key not in seen_force_keys and val is not None:
            missing_entries.append(f'{key}={val}')
            modified_count += 1
    if missing_entries:
        output_lines.append('')
        output_lines.append('# --- Options added by transform_to_microvm.py ---')
        output_lines.extend(missing_entries)

    # Add a header comment
    header = [
        '# Fedora microVM kernel config for MMIO virtio devices',
        '# Based on Fedora f40 kernel-x86_64-fedora.config',
        '# Stripped for microVM use (no PCI, no physical hardware drivers)',
        '# Reference: https://github.com/firecracker-microvm/firecracker/blob/main/resources/guest_configs/microvm-kernel-ci-x86_64-6.1.config',
        '#',
    ]

    final_output = header + output_lines

    with open(output_file, 'w', newline='\n') as f:
        for line in final_output:
            f.write(line + '\n')

    print(f"Config transformation complete:")
    print(f"  Input:    {input_file} ({len(lines)} lines)")
    print(f"  Output:   {output_file} ({len(final_output)} lines)")
    print(f"  Kept:     {kept_count}")
    print(f"  Modified: {modified_count} (=m -> =y, or forced values)")
    print(f"  Removed:  {removed_count}")
    print()
    print("Run 'make olddefconfig' after to validate and fill in defaults.")


if __name__ == '__main__':
    main()
