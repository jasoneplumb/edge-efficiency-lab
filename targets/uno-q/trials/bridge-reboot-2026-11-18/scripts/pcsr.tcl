# Sample the STM32's program counter through DWT_PCSR, without halting the core; DEMCR is put back afterwards.
init
set d [mrw 0xE000EDFC]
echo "DEMCR [format 0x%08x $d]"
mww 0xE000EDFC [expr {$d | 0x01000000}]
echo "DWT_CTRL [format 0x%08x [mrw 0xE0001000]]"
for {set i 0} {$i < 24} {incr i} { echo "PCSR [format 0x%08x [mrw 0xE000101C]]" }
mww 0xE000EDFC $d
echo "DEMCR_RESTORED [format 0x%08x [mrw 0xE000EDFC]]"
shutdown
