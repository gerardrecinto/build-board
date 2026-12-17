// SPDX-License-Identifier: Apache-2.0
#include "accel/model.h"
#include <string.h>

void accel_ref_relu(const int8_t *in, uint32_t n, int8_t *out)
{
    for (uint32_t i = 0; i < n; i++)
        if (in[i] < 0)
            out[i] = 0;
        else
            out[i] = in[i];
}

int32_t accel_ref_dot(const int8_t *a, const int8_t *b, uint32_t n)
{
    int32_t acc = 0;
    for (uint32_t i = 0; i < n; i++)
        acc += (int32_t)a[i] * (int32_t)b[i];
    return acc;
}

void accel_ref_matvec(const int8_t *w, const int8_t *x, uint32_t rows, uint32_t cols,
                      int32_t *out)
{
    for (uint32_t r = 0; r < rows; r++)
        out[r] = accel_ref_dot(w + (size_t)r * cols, x, cols);
}

void accel_model_init(accel_model_t *m, accel_regs_t *regs,
                      void (*irq_cb)(void *), void *irq_ctx)
{
    memset(m, 0, sizeof *m);
    m->regs = regs;
    m->irq_cb = irq_cb;
    m->irq_ctx = irq_ctx;
    memset((void *)regs, 0, sizeof *regs);
    regs->id = ACCEL_ID_VALUE;
}

static void raise_irq(accel_model_t *m, uint32_t bits)
{
    m->regs->irq_stat |= bits;
    if ((m->regs->ctrl & CTRL_IRQ_EN) && m->irq_cb)
        m->irq_cb(m->irq_ctx);
}

static void set_error(accel_model_t *m, uint32_t code)
{
    uint32_t st = m->regs->status;
    st |= ST_ERROR;
    st &= ~(ST_BUSY | ST_READY | ST_DONE);
    st = FIELD_SET(st, ST_ERR_SHIFT, ST_ERR_MASK, code);
    m->regs->status = st;
    m->busy_ticks = 0;
    raise_irq(m, IRQ_FAULT);
}

static int in_dev(uint32_t off, uint32_t len)
{
    return off <= ACCEL_DEVMEM_SIZE && len <= ACCEL_DEVMEM_SIZE - off;
}

/* returns 0 if the command registers describe a valid job */
static int validate(const accel_regs_t *r)
{
    uint32_t in = r->in_len, out = r->out_len;
    if (!in_dev(r->in_off, in) || !in_dev(r->out_off, out))
        return -1;
    switch (r->cmd_op) {
    case OP_RELU:
        return out >= in && in > 0 ? 0 : -1;
    case OP_DOT:
        return (in % 2 == 0) && in > 0 && out >= 4 ? 0 : -1;
    case OP_MATVEC: {
        uint32_t rows = out / 4;
        if (in == 0 || rows == 0)
            return -1;
        return in_dev(r->w_off, rows * in) ? 0 : -1;
    }
    default:
        return -1;
    }
}

static void run_workload(accel_model_t *m)
{
    accel_regs_t *r = m->regs;
    uint8_t *mem = m->dev_mem;
    uint32_t in = r->in_len;
    switch (r->cmd_op) {
    case OP_RELU:
        accel_ref_relu((const int8_t *)(mem + r->in_off), in, (int8_t *)(mem + r->out_off));
        r->out_len = in;
        break;
    case OP_DOT: {
        uint32_t n = in / 2;
        int32_t v = accel_ref_dot((const int8_t *)(mem + r->in_off),
                                  (const int8_t *)(mem + r->in_off + n), n);
        memcpy(mem + r->out_off, &v, 4);
        r->out_len = 4;
        break;
    }
    case OP_MATVEC: {
        uint32_t rows = r->out_len / 4;
        for (uint32_t i = 0; i < rows; i++) {
            int32_t v = accel_ref_dot((const int8_t *)(mem + r->w_off + (size_t)i * in),
                                      (const int8_t *)(mem + r->in_off), in);
            memcpy(mem + r->out_off + (size_t)i * 4, &v, 4);
        }
        r->out_len = rows * 4;
        break;
    }
    default:
        break;
    }
}

static void complete(accel_model_t *m)
{
    accel_regs_t *r = m->regs;
    if (r->fault_inject & FI_DMA_ERR) {
        r->fault_inject &= ~FI_DMA_ERR;
        set_error(m, ERR_DMA);
        return;
    }
    run_workload(m);
    if (r->fault_inject & FI_BAD_RESULT) {
        r->fault_inject &= ~FI_BAD_RESULT;
        m->dev_mem[r->out_off] ^= 0x01u;
    }
    r->status = (r->status & ~ST_BUSY) | ST_DONE | ST_READY;
    raise_irq(m, IRQ_DONE);
}

void accel_model_tick(accel_model_t *m)
{
    accel_regs_t *r = m->regs;
    m->tick_count++;
    r->cycles = m->tick_count;

    /* write-1-to-clear emulation */
    if (r->irq_clr) {
        r->irq_stat &= ~r->irq_clr;
        r->irq_clr = 0;
    }

    /* watchdog */
    if (r->wdt_load != m->wdt_prev_load) {
        m->wdt_prev_load = r->wdt_load;
        m->wdt_count = r->wdt_load;
    }
    if (r->wdt_kick) {
        r->wdt_kick = 0;
        m->wdt_count = r->wdt_load;
    }
    if (r->wdt_load && m->wdt_count) {
        m->wdt_count--;
        if (m->wdt_count == 0) {
            m->wdt_count = r->wdt_load;
            set_error(m, ERR_WDT);
            return;
        }
    }

    uint32_t ctrl = r->ctrl;
    if (ctrl & CTRL_RESET) {
        r->status = ST_IN_RESET;
        m->reset_ticks = 2;
        m->busy_ticks = 0;
        m->hung = 0;
        r->fault_inject = 0;
        r->irq_stat = 0;
        if (ctrl & CTRL_ENABLE)
            set_error(m, ERR_BAD_INIT);
        return;
    }
    if (r->status & ST_IN_RESET) {
        if (ctrl & CTRL_ENABLE) { /* enabled before reset was released */
            r->status &= ~ST_IN_RESET;
            set_error(m, ERR_BAD_INIT);
            return;
        }
        if (m->reset_ticks)
            m->reset_ticks--;
        if (m->reset_ticks == 0)
            r->status &= ~ST_IN_RESET;
        return;
    }
    if (!(ctrl & CTRL_ENABLE)) {
        r->status &= ~(ST_READY | ST_BUSY);
        return;
    }
    if (r->status & ST_ERROR)
        return; /* sticky until reset */

    if (!(r->status & (ST_BUSY)))
        r->status |= ST_READY;

    if (ctrl & CTRL_START) {
        r->ctrl &= ~CTRL_START;
        if (!(r->status & ST_READY) || validate(r) != 0) {
            set_error(m, ERR_BAD_CMD);
            return;
        }
        r->status = (r->status & ~(ST_READY | ST_DONE)) | ST_BUSY;
        m->busy_ticks = 2 + r->in_len / 16;
        if (r->fault_inject & FI_HANG)
            m->hung = 1;
        return;
    }
    if (r->status & ST_BUSY) {
        if (m->hung)
            return;
        if (m->busy_ticks)
            m->busy_ticks--;
        if (m->busy_ticks == 0)
            complete(m);
    }
}
