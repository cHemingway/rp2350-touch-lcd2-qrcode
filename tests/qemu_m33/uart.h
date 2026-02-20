/*
 * Minimal UART output for MPS2-AN505 (QEMU).
 *
 * The CMSDK APB UART0 at 0x40200000 is connected to QEMU's first serial
 * port.  With -nographic, that serial maps to the host terminal — giving
 * us reliable text output without any semihosting involvement.
 *
 * Only TX is implemented; there's no RX or baud-rate configuration
 * because QEMU's UART model doesn't require it.
 */
#ifndef UART_H
#define UART_H

#include <stdint.h>

/* CMSDK APB UART0 registers — secure alias (0x50200000).
 *
 * MPS2-AN505 boots in secure mode; the non-secure alias at 0x40200000
 * is behind a Peripheral Protection Controller that may not be configured.
 * Using the secure alias avoids that issue entirely. */
#define UART0_BASE     0x50200000U
#define UART0_DR       (*(volatile uint32_t *)(UART0_BASE + 0x00U))  /* Data */
#define UART0_STATE    (*(volatile uint32_t *)(UART0_BASE + 0x04U))  /* Status */
#define UART0_CTRL     (*(volatile uint32_t *)(UART0_BASE + 0x08U))  /* Control */
#define UART0_BAUDDIV  (*(volatile uint32_t *)(UART0_BASE + 0x10U))  /* Baud divisor */

/* State register bits */
#define UART_STATE_TXFULL  (1U << 0)

/* Control register bits */
#define UART_CTRL_TX_EN    (1U << 0)

static inline void uart_init(void)
{
    UART0_BAUDDIV = 16;          /* must be non-zero for QEMU CMSDK UART */
    UART0_CTRL    = UART_CTRL_TX_EN;
}

static inline void uart_putc(char c)
{
    while (UART0_STATE & UART_STATE_TXFULL) { /* wait */ }
    UART0_DR = (uint32_t)(unsigned char)c;
}

static inline void uart_puts(const char *s)
{
    while (*s)
        uart_putc(*s++);
}

static inline void uart_putint(int n)
{
    if (n < 0) { uart_putc('-'); n = -n; }
    char buf[12];
    int  i = 0;
    if (n == 0) { uart_putc('0'); return; }
    while (n > 0) { buf[i++] = '0' + (n % 10); n /= 10; }
    while (i-- > 0) uart_putc(buf[i]);
}

static inline void uart_nl(void)
{
    uart_putc('\n');
}

#endif /* UART_H */
