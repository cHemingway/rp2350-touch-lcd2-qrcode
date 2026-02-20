/*
 * Linker script for Cortex-M33 on QEMU MPS2-AN505.
 *
 * Memory map follows the Arm MPS2-AN505 FPGA image:
 *   SSRAM-0 (4 MB) @ 0x10000000 (secure alias) — code + data
 *   Internal SRAM   @ 0x20000000 is only 128 KB in QEMU, too small
 *   for quirc, so we put everything in the large SSRAM-0.
 *
 * Inspired by:
 *   https://github.com/ajblane/armv8m-hello
 *   https://github.com/passingduck/cortex-m-hello-world
 */

MEMORY
{
    /* Single 4 MB region for both code and data.
     * Code/rodata at the bottom, .data/.bss/heap above, stack at top. */
    FLASH (rx)  : ORIGIN = 0x10000000, LENGTH = 512K
    RAM   (rwx) : ORIGIN = 0x10080000, LENGTH = 3584K   /* starts after 512K code */
}

ENTRY(Reset_Handler)

SECTIONS
{
    /* Code + read-only data in FLASH */
    .text :
    {
        KEEP(*(.isr_vector))
        *(.text*)
        *(.rodata*)
        . = ALIGN(4);
        _etext = .;
    } > FLASH

    /* Load address of .data (stays in FLASH until copied to RAM) */
    _sidata = LOADADDR(.data);

    /* Initialised data — lives in RAM, loaded from FLASH */
    .data :
    {
        . = ALIGN(4);
        _sdata = .;
        *(.data*)
        . = ALIGN(4);
        _edata = .;
    } > RAM AT > FLASH

    /* Zero-initialised data */
    .bss :
    {
        . = ALIGN(4);
        _sbss = .;
        __bss_start__ = .;
        *(.bss*)
        *(COMMON)
        . = ALIGN(4);
        _ebss = .;
        __bss_end__ = .;
    } > RAM

    . = ALIGN(8);
    _end  = .;
    end   = .;
    __end__ = .;

    /* Stack at the very top of RAM */
    __StackTop = ORIGIN(RAM) + LENGTH(RAM);
}
