#!/bin/sh
set -eu
exec "$1" -machine virt -cpu rv64,v=true,vlen=128,elen=64 -accel tcg -smp 2 -m 512M -bios /opt/rvvm/boot/fw_dynamic.bin -kernel /opt/rvvm/boot/Image -initrd /opt/rvvm/boot/rootfs.cpio -append 'console=ttyS0 rdinit=/init loglevel=3 nokaslr' -display none -monitor none -serial stdio -qmp unix:/app/console.qmp,server=on,wait=off
