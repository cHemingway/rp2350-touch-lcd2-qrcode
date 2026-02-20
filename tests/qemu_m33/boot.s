/*
 * Minimal Cortex-M33 boot code for QEMU MPS2-AN505.
 *
 * Inspired by:
 *   https://github.com/ajblane/armv8m-hello       (vector table layout)
 *   https://github.com/passingduck/cortex-m-hello-world (linker / boot)
 */

    .syntax unified
    .cpu    cortex-m33
    .thumb

/* ---- Vector table ---------------------------------------------------- */
    .section .isr_vector, "a", %progbits
    .align 2
    .global __isr_vector

__isr_vector:
    .long   __StackTop          /* Initial stack pointer            */
    .long   Reset_Handler       /* Reset                            */
    .long   NMI_Handler         /* NMI                              */
    .long   HardFault_Handler   /* Hard fault                       */
    .long   MemManage_Handler   /* MPU fault                        */
    .long   BusFault_Handler    /* Bus fault                        */
    .long   UsageFault_Handler  /* Usage fault                      */
    .long   SecureFault_Handler /* Secure fault (ARMv8-M)           */
    .long   0                   /* Reserved                         */
    .long   0                   /* Reserved                         */
    .long   0                   /* Reserved                         */
    .long   SVC_Handler         /* SVCall                           */
    .long   0                   /* Reserved                         */
    .long   0                   /* Reserved                         */
    .long   PendSV_Handler      /* PendSV                           */
    .long   SysTick_Handler     /* SysTick                          */

/* ---- Reset handler --------------------------------------------------- */
    .text
    .thumb_func
    .global Reset_Handler
    .type   Reset_Handler, %function

Reset_Handler:
    /* Enable FPU (CP10/CP11 full access) — required when using -mfloat-abi=hard
       because libc and application code will use FPU registers for arguments.
       Without this, the first FP instruction triggers a UsageFault. */
    ldr     r0, =0xE000ED88     /* CPACR address */
    ldr     r1, [r0]
    orr     r1, r1, #(0xF << 20) /* Set CP10 and CP11 to Full Access (bits 20-23) */
    str     r1, [r0]
    dsb                         /* Ensure write completes */
    isb                         /* Flush pipeline */

    /* Copy .data from FLASH (load address) to RAM (run address) */
    ldr     r0, =_sidata
    ldr     r1, =_sdata
    ldr     r2, =_edata
    cmp     r1, r2
    beq     .Ldata_done
.Ldata_copy:
    ldr     r3, [r0], #4
    str     r3, [r1], #4
    cmp     r1, r2
    blt     .Ldata_copy
.Ldata_done:

    /* Zero .bss */
    ldr     r0, =_sbss
    ldr     r1, =_ebss
    movs    r2, #0
    cmp     r0, r1
    beq     .Lbss_done
.Lbss_zero:
    str     r2, [r0], #4
    cmp     r0, r1
    blt     .Lbss_zero
.Lbss_done:

    /* Initialise UART0 (secure alias) — must happen before main so
     * the I/O writes live in their own Translation Block, avoiding
     * the cpu_io_recompile TB-rewind issue in QEMU 10.x. */
    ldr     r0, =0x50200010     /* UART0_BAUDDIV (secure alias) */
    movs    r1, #16
    str     r1, [r0]
    ldr     r0, =0x50200008     /* UART0_CTRL */
    movs    r1, #1              /* TX enable */
    str     r1, [r0]

    /* Call main() */
    bl      main

    /* If main returns, loop with WFI.  gtimeout kills the QEMU process
     * after the test harness has seen PASS/FAIL on the UART output. */
.Lhalt:
    wfi
    b       .Lhalt

/* ---- Default fault / interrupt stubs --------------------------------- */
    .thumb_func
    .weak NMI_Handler
NMI_Handler:
    b .

    .thumb_func
    .weak HardFault_Handler
HardFault_Handler:
    b .

    .thumb_func
    .weak MemManage_Handler
MemManage_Handler:
    b .

    .thumb_func
    .weak BusFault_Handler
BusFault_Handler:
    b .

    .thumb_func
    .weak UsageFault_Handler
UsageFault_Handler:
    b .

    .thumb_func
    .weak SecureFault_Handler
SecureFault_Handler:
    b .

    .thumb_func
    .weak SVC_Handler
SVC_Handler:
    b .

    .thumb_func
    .weak PendSV_Handler
PendSV_Handler:
    b .

    .thumb_func
    .weak SysTick_Handler
SysTick_Handler:
    b .
