# Read the STM32U585's reset flags, RCC_CSR (RM0456: RCC 0x46020C00, CSR at +0xF4), without halting the core.
# Bits: 31 LPWRRSTF 30 WWDGRSTF 29 IWDGRSTF 28 SFTRSTF 27 BORRSTF 26 PINRSTF 25 OBLRSTF; writing 1 to bit 23 (RMVF) clears them.
init
set v [mrw 0x46020CF4]
set names {31 LPWR 30 WWDG 29 IWDG 28 SFT 27 BOR 26 PIN 25 OBL}
set on {}
foreach {b n} $names { if {($v >> $b) & 1} { lappend on $n } }
echo "RCC_CSR [format 0x%08x $v] flags {$on}"
shutdown
