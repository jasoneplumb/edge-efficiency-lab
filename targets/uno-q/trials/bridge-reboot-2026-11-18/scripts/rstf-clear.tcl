# Clear the STM32U585's reset flags (RCC_CSR.RMVF, bit 23), then read them back. Changes no other bit.
init
set v [mrw 0x46020CF4]
echo "RCC_CSR_BEFORE [format 0x%08x $v]"
mww 0x46020CF4 [expr {$v | 0x00800000}]
echo "RCC_CSR_AFTER [format 0x%08x [mrw 0x46020CF4]]"
shutdown
