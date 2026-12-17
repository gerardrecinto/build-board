// SPDX-License-Identifier: Apache-2.0
#include "accel/driver.h"
#include "accel/dma.h"
#include "accel_hal.h"
#include <stdlib.h>
#include <string.h>

#define DEFAULT_TIMEOUT 400u
#define CMDQ_BYTES 512u
#define CQ_BYTES 256u

struct accel_dev {
    accel_regs_t *regs;
    int own_regs;
    accel_model_t hw;
    ctrlfw_t fw;
    accel_queue_t cmdq;
    accel_queue_t cq;
    uint8_t *cmdq_store;
    uint8_t *cq_store;
    dma_t dma;
    accel_cfg_t cfg;
    uint32_t next_tag;
    uint32_t last_err;
};

const char *accel_strerror(accel_status_t s)
{
    switch (s) {
    case ACCEL_OK: return "ok";
    case ACCEL_E_INVAL: return "invalid argument";
    case ACCEL_E_TIMEOUT: return "timeout";
    case ACCEL_E_HW: return "hardware error";
    case ACCEL_E_DMA: return "dma error";
    case ACCEL_E_BUSY: return "busy";
    case ACCEL_E_NOMEM: return "out of memory";
    case ACCEL_E_INIT: return "init failed";
    }
    return "unknown";
}

uint32_t accel_driver_abi(void) { return ACCEL_DRIVER_ABI; }

static void irq_trampoline(void *ctx)
{
    ctrlfw_isr(&((accel_dev_t *)ctx)->fw);
}

/* one unit of simulated time: firmware loop body, then the hardware */
static void sim_step(accel_dev_t *d)
{
    ctrlfw_tick(&d->fw);
    ctrlfw_poll(&d->fw);
    accel_model_tick(&d->hw);
}

void accel_debug_step(accel_dev_t *d, uint32_t n)
{
    while (n--)
        sim_step(d);
}

static int wait_status(accel_dev_t *d, uint32_t mask, uint32_t want, uint32_t max_steps)
{
    while (max_steps--) {
        sim_step(d);
        if ((d->regs->status & mask) == want)
            return 0;
        if (d->regs->status & ST_ERROR)
            return -1;
    }
    return -1;
}

/* Bring-up order matters: assert reset, release reset, wait until the
 * engine leaves reset, only then enable. */
static accel_status_t bring_up(accel_dev_t *d)
{
    accel_regs_t *r = d->regs;
    r->ctrl = CTRL_RESET;
    sim_step(d);
    r->ctrl = 0;
    if (wait_status(d, ST_IN_RESET, 0, 16) != 0)
        return ACCEL_E_INIT;
    r->ctrl = CTRL_ENABLE | (d->cfg.use_irq ? CTRL_IRQ_EN : 0);
    if (wait_status(d, ST_READY, ST_READY, 16) != 0) {
        d->last_err = ST_ERR_CODE(r->status);
        return ACCEL_E_INIT;
    }
    if (r->id != ACCEL_ID_VALUE)
        return ACCEL_E_INIT;
    return ACCEL_OK;
}

static accel_status_t boot_fw(accel_dev_t *d)
{
    accel_cmdq_init(&d->cmdq, d->cmdq_store, CMDQ_BYTES);
    accel_cmdq_init(&d->cq, d->cq_store, CQ_BYTES);
    return ctrlfw_boot(&d->fw, &d->hw, &d->cmdq, &d->cq, d->cfg.use_irq) == BOOT_OK
               ? ACCEL_OK
               : ACCEL_E_INIT;
}

accel_status_t accel_dev_open(accel_dev_t **out, const accel_cfg_t *cfg)
{
    if (!out)
        return ACCEL_E_INVAL;
    *out = NULL;
    accel_dev_t *d = calloc(1, sizeof *d);
    if (!d)
        return ACCEL_E_NOMEM;
    if (cfg)
        d->cfg = *cfg;
    if (!d->cfg.timeout_ticks)
        d->cfg.timeout_ticks = DEFAULT_TIMEOUT;
    d->regs = d->cfg.regs;
    if (!d->regs) {
        d->regs = calloc(1, sizeof *d->regs);
        d->own_regs = 1;
    }
    d->cmdq_store = malloc(CMDQ_BYTES);
    d->cq_store = malloc(CQ_BYTES);
    if (!d->regs || !d->cmdq_store || !d->cq_store) {
        accel_dev_close(d);
        return ACCEL_E_NOMEM;
    }
    accel_model_init(&d->hw, d->regs, irq_trampoline, d);
    hal_irq_set_handler(irq_trampoline, d);
    dma_init(&d->dma, 64);
    d->next_tag = 1;
    accel_status_t s = boot_fw(d);
    if (s == ACCEL_OK)
        s = bring_up(d);
    if (s != ACCEL_OK) {
        accel_dev_close(d);
        return s;
    }
    *out = d;
    return ACCEL_OK;
}

void accel_dev_close(accel_dev_t *d)
{
    if (!d)
        return;
    free(d->cmdq_store);
    free(d->cq_store);
    if (d->own_regs)
        free(d->regs);
    free(d);
}

accel_status_t accel_dev_recover(accel_dev_t *d)
{
    accel_cmpl_t junk;
    while (accel_cmplq_pop(&d->cq, &junk))
        ;
    accel_cmd_t cjunk;
    while (accel_cmdq_pop(&d->cmdq, &cjunk))
        ;
    accel_status_t s = boot_fw(d);
    if (s == ACCEL_OK)
        s = bring_up(d);
    return s;
}

void accel_inject_fault(accel_dev_t *d, uint32_t mask) { d->regs->fault_inject |= mask; }
void accel_debug_stall_firmware(accel_dev_t *d, int stall) { d->fw.stall = stall; }
void accel_debug_dma_bus_error(accel_dev_t *d) { d->dma.inject_bus_error = 1; }
uint32_t accel_last_err_code(const accel_dev_t *d) { return d->last_err; }
const ctrlfw_stats_t *accel_fw_stats(const accel_dev_t *d) { return &d->fw.stats; }
fw_state_t accel_fw_state(const accel_dev_t *d) { return d->fw.state; }

static uint32_t align16(uint32_t v) { return (v + 15u) & ~15u; }

static accel_status_t do_dma(accel_dev_t *d)
{
    dma_run(&d->dma);
    return d->dma.state == DMA_DONE ? ACCEL_OK : ACCEL_E_DMA;
}

accel_status_t accel_run(accel_dev_t *d, accel_job_t *job)
{
    if (!d || !job || !job->in || !job->out || job->in_len == 0)
        return ACCEL_E_INVAL;
    if (job->op == OP_MATVEC && (!job->weights || job->w_len == 0))
        return ACCEL_E_INVAL;

    uint32_t in_off = 0;
    uint32_t w_off = align16(in_off + job->in_len);
    uint32_t out_off = align16(w_off + job->w_len);
    if ((uint64_t)out_off + job->out_len > ACCEL_DEVMEM_SIZE)
        return ACCEL_E_NOMEM;

    if (dma_to_device(&d->dma, d->hw.dev_mem, ACCEL_DEVMEM_SIZE, in_off, job->in, job->in_len) != 0)
        return ACCEL_E_DMA;
    accel_status_t s = do_dma(d);
    if (s != ACCEL_OK)
        return s;
    if (job->w_len) {
        if (dma_to_device(&d->dma, d->hw.dev_mem, ACCEL_DEVMEM_SIZE, w_off, job->weights, job->w_len) != 0)
            return ACCEL_E_DMA;
        s = do_dma(d);
        if (s != ACCEL_OK)
            return s;
    }

    accel_cmd_t cmd = { d->next_tag++, job->op, in_off, job->in_len, w_off, out_off,
                        job->out_len, d->cfg.timeout_ticks };
    if (!accel_cmdq_push(&d->cmdq, &cmd))
        return ACCEL_E_BUSY;

    accel_cmpl_t c;
    uint32_t budget = d->cfg.timeout_ticks + 64u;
    while (budget--) {
        sim_step(d);
        if (accel_cmplq_pop(&d->cq, &c))
            goto got;
    }
    return ACCEL_E_TIMEOUT;

got:
    if (c.status == CMPL_TIMEOUT) {
        accel_dev_recover(d);
        return ACCEL_E_TIMEOUT;
    }
    if (c.status != CMPL_OK) {
        d->last_err = c.err_code;
        accel_status_t e = c.err_code == ERR_DMA ? ACCEL_E_DMA
                           : c.err_code == ERR_BAD_CMD ? ACCEL_E_INVAL
                                                       : ACCEL_E_HW;
        accel_dev_recover(d);
        return e;
    }
    if (c.out_len > job->out_len)
        return ACCEL_E_HW;
    if (dma_from_device(&d->dma, job->out, d->hw.dev_mem, ACCEL_DEVMEM_SIZE, out_off, c.out_len) != 0)
        return ACCEL_E_DMA;
    s = do_dma(d);
    if (s != ACCEL_OK)
        return s;
    job->out_len = c.out_len;
    return ACCEL_OK;
}
