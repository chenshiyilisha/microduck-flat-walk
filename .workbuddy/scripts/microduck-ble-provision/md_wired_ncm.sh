#!/bin/bash
# 在 Radxa ZERO 3W 板上配置/回滚 USB OTG NCM gadget。
# 依据：radxa-otgutils 官方脚本 src/radxa-otgutils (github.com/radxa-pkg/radxa-otgutils, main)
# 用法： bash md_wired_ncm.sh <UDC> setup|status|rollback
#   UDC 例：fcc00000.usb （板上 /sys/class/udc/ 下实际名字）
# setup 全部为内存态 configfs 操作，不写 /boot、不改 extlinux.conf、不重启。
# rollback 解绑 UDC 并移除本次创建的 gadget，恢复原状。
set -e

UDC="$1"
ACTION="${2:-status}"
G="/sys/kernel/config/usb_gadget/$UDC"

die() { echo "ERR: $*" >&2; exit 2; }

case "$ACTION" in
  setup)
    [ -e "/sys/class/udc/$UDC" ] || die "UDC $UDC 不存在（/sys/class/udc 下无此设备）"
    [ -d /sys/kernel/config ] || die "configfs 未挂载"
    # libcomposite 在本板内核为内建(y)，无需 modprobe；若其它平台为模块则尝试加载（失败不致命）。
    if command -v modprobe >/dev/null 2>&1; then modprobe libcomposite 2>/dev/null || true; fi
    if [ ! -e "$G" ]; then
      mkdir -p "$G"
      echo "0x1d6b" > "$G/idVendor"      # Linux Foundation（官方脚本原值）
      echo "0x0104" > "$G/idProduct"     # Multifunction Composite Gadget
      echo "0x0100" > "$G/bcdDevice"
      echo "0x0200" > "$G/bcdUSB"        # USB 2.0
      echo "0xEF"   > "$G/bDeviceClass"
      echo "0x02"   > "$G/bDeviceSubClass"
      echo "0x01"   > "$G/bDeviceProtocol"
    fi
    if [ ! -e "$G/strings/0x409" ]; then
      mkdir -p "$G/strings/0x409"
      echo "0123456789ABCDEF" > "$G/strings/0x409/serialnumber"
      echo "Radxa"            > "$G/strings/0x409/manufacturer"
      echo "OTG Utils"        > "$G/strings/0x409/product"
    fi
    if [ ! -e "$G/configs/r.1" ]; then
      mkdir -p "$G/configs/r.1"
      echo "500" > "$G/configs/r.1/MaxPower"
    fi
    if [ ! -e "$G/configs/r.1/strings/0x409" ]; then
      mkdir -p "$G/configs/r.1/strings/0x409"
      echo "USB Composite Device" > "$G/configs/r.1/strings/0x409/configuration"
    fi
    if [ ! -e "$G/functions/ncm.usb0" ]; then
      mkdir -p "$G/functions/ncm.usb0"
    fi
    if [ ! -e "$G/configs/r.1/ncm.usb0" ]; then
      ln -s "$G/functions/ncm.usb0" "$G/configs/r.1/ncm.usb0"
    fi
    # 绑定 UDC（若已绑定他处先解绑）
    [ -z "$(cat "$G/UDC" 2>/dev/null)" ] || echo "" > "$G/UDC"
    echo "$UDC" > "$G/UDC"
    echo "SETUP_DONE udc=$UDC"
    ;;

  rollback)
    [ -e "$G" ] || { echo "ROLLBACK_NOOP: $G 不存在"; exit 0; }
    if [ -n "$(cat "$G/UDC" 2>/dev/null)" ]; then
      echo "" > "$G/UDC"
    fi
    [ ! -e "$G/configs/r.1/ncm.usb0" ] || rm "$G/configs/r.1/ncm.usb0"
    [ ! -e "$G/functions/ncm.usb0" ]   || rmdir "$G/functions/ncm.usb0"
    [ ! -e "$G/configs/r.1/strings/0x409" ] || rmdir "$G/configs/r.1/strings/0x409"
    [ ! -e "$G/configs/r.1" ] || rmdir "$G/configs/r.1"
    [ ! -e "$G/strings/0x409" ] || rmdir "$G/strings/0x409"
    [ ! -e "$G" ] || rmdir "$G"
    echo "ROLLBACK_DONE"
    ;;

  status)
    echo "UDC=$UDC gadget=$G exists=$([ -e "$G" ] && echo yes || echo no)"
    [ -e "$G" ] || exit 0
    echo -n "bound_UDC="; cat "$G/UDC" 2>/dev/null; echo
    echo -n "udc_state="; cat "/sys/class/udc/$UDC/state" 2>/dev/null; echo
    echo -n "is_a_peripheral="; cat "/sys/class/udc/$UDC/is_a_peripheral" 2>/dev/null; echo
    echo -n "current_speed="; cat "/sys/class/udc/$UDC/current_speed" 2>/dev/null; echo
    echo "functions:"; ls -1 "$G/functions" 2>/dev/null
    echo "configs:"; ls -1 "$G/configs/r.1" 2>/dev/null
    echo "usb0:"; ip -brief link show usb0 2>/dev/null || echo "  (no usb0)"
    ;;

  *)
    die "用法: $0 <UDC> setup|status|rollback"
    ;;
esac
