/*
 * DWT Cycle Counter helpers for Cortex-M33 (ARMv8-M).
 *
 * Uses the Data Watchpoint and Trace (DWT) unit's CYCCNT register
 * for precise cycle counting.  Works on real hardware and in QEMU
 * (QEMU returns instruction counts, which are a reasonable proxy).
 */
#ifndef DWT_H
#define DWT_H

#include <stdint.h>

/* CoreDebug and DWT register addresses */
#define DEMCR    (*(volatile uint32_t *)0xE000EDFC)  /* Debug Exception & Monitor Control */
#define DWT_CTRL (*(volatile uint32_t *)0xE0001000)  /* DWT Control */
#define DWT_CYCCNT (*(volatile uint32_t *)0xE0001004)  /* DWT Cycle Count */

#define DEMCR_TRCENA   (1U << 24)
#define DWT_CTRL_CYCCNTENA (1U << 0)

static inline void dwt_init(void)
{
    DEMCR    |= DEMCR_TRCENA;           /* Enable DWT/ITM */
    DWT_CYCCNT = 0;                      /* Reset counter */
    DWT_CTRL |= DWT_CTRL_CYCCNTENA;     /* Start counting */
}

static inline void dwt_reset(void)
{
    DWT_CYCCNT = 0;
}

static inline uint32_t dwt_read(void)
{
    return DWT_CYCCNT;
}

#endif /* DWT_H */
