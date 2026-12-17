// SPDX-License-Identifier: Apache-2.0
#include "accel/ctrlfw.h"
#include "accel_hal.h"
#include <string.h>

const char *ctrlfw_state_name(fw_state_t s)
{
    static const char *const names[] = { "BOOT", "IDLE", "RUNNING", "FAULT" };
    return (unsigned)s < 4 ? names[s] : "?";
}

static int memtest(accel_model_t *hw)
{
    static const uint8_t pat[2] = { 0xA5, 0x5A };
    for (int p = 0; p < 2; p++) {
        memset(hw->dev_mem, pat[p], sizeof hw->dev_mem);
        for (uint32_t i = 0; i < sizeof hw->dev_mem; i++)
            if (hw->dev_mem[i] != pat[p])
                return -1;
    }
    memset(hw->dev_mem, 0, sizeof hw->dev_mem);
    return 0;
}

boot_result_t ctrlfw_boot(ctrlfw_t *fw, accel_model_t *hw, accel_queue_t *cmdq,
                          accel_queue_t *cq, int use_irq)
{
    ctrlfw_stats_t keep = fw->stats; /* stats survive a watchdog reboot */
    memset(fw, 0, sizeof *fw);
    fw->stats = keep;
    fw->stats.boots++;
    fw->hw = hw;
    fw->cmdq = cmdq;
    fw->cq = cq;
    fw->use_irq = use_irq;
    fw->state = FW_BOOT;

    hal_puts("[fw] boot: memtest\n");
    if (memtest(hw) != 0)
        return BOOT_ERR_MEM;
    hal_puts("[fw] boot: id check\n");
    if (hw->regs->id != ACCEL_ID_VALUE)
        return BOOT_ERR_ID;
    hal_puts("[fw] boot: arm watchdog\n");
    hw->regs->wdt_load = CTRLFW_WDT_TICKS;
    hw->regs->wdt_kick = 1;
    fw->state = FW_IDLE;
    hal_puts("[fw] boot: idle\n");
    return BOOT_OK;
}

void ctrlfw_tick(ctrlfw_t *fw)
{
    fw->now++;
}

void ctrlfw_isr(ctrlfw_t *fw)
{
    fw->hw->regs->irq_clr = IRQ_DONE | IRQ_FAULT;
    fw->irq_flag = 1;
}

static void complete(ctrlfw_t *fw, int32_t status, uint32_t err, uint32_t out_len)
{
    accel_cmpl_t c;
    c.tag = fw->cur.tag;
    c.status = status;
    c.err_code = err;
    c.out_len = out_len;
    c.ticks = fw->now - fw->started_at;
    accel_cmplq_push(fw->cq, &c);
    if (status == CMPL_OK)
        fw->stats.completed++;
}

static void start_cmd(ctrlfw_t *fw)
{
    accel_regs_t *r = fw->hw->regs;
    if (!(r->ctrl & CTRL_ENABLE) || !(r->status & ST_READY)) {
        complete(fw, CMPL_NOT_READY, ST_ERR_CODE(r->status), 0);
        return;
    }
    r->cmd_op = fw->cur.op;
    r->in_off = fw->cur.in_off;
    r->in_len = fw->cur.in_len;
    r->w_off = fw->cur.w_off;
    r->out_off = fw->cur.out_off;
    r->out_len = fw->cur.out_len;
    r->ctrl |= CTRL_START;
    fw->irq_flag = 0;
    fw->started_at = fw->now;
    fw->deadline = fw->now + fw->cur.timeout_ticks;
    fw->state = FW_RUNNING;
}

void ctrlfw_poll(ctrlfw_t *fw)
{
    accel_regs_t *r = fw->hw->regs;
    if (!fw->stall)
        r->wdt_kick = 1;

    uint32_t st = r->status;
    switch (fw->state) {
    case FW_IDLE:
        if (st & ST_ERROR) {
            fw->state = FW_FAULT;
            fw->stats.faults++;
            if (ST_ERR_CODE(st) == ERR_WDT)
                fw->stats.wdt_resets++;
            break;
        }
        if (accel_cmdq_pop(fw->cmdq, &fw->cur))
            start_cmd(fw);
        break;
    case FW_RUNNING: {
        int done = fw->use_irq ? (fw->irq_flag && (st & ST_DONE)) : (st & ST_DONE) != 0;
        if (st & ST_ERROR) {
            complete(fw, CMPL_HW_ERROR, ST_ERR_CODE(st), 0);
            fw->state = FW_FAULT;
            fw->stats.faults++;
            if (ST_ERR_CODE(st) == ERR_WDT)
                fw->stats.wdt_resets++;
        } else if (done) {
            complete(fw, CMPL_OK, 0, r->out_len);
            fw->state = FW_IDLE;
        } else if (fw->now >= fw->deadline) {
            complete(fw, CMPL_TIMEOUT, 0, 0);
            fw->state = FW_FAULT;
            fw->stats.timeouts++;
        }
        break;
    }
    case FW_FAULT:
        /* the host driver resets the engine; we resume when it is ready again */
        if ((st & ST_READY) && !(st & ST_ERROR))
            fw->state = FW_IDLE;
        break;
    case FW_BOOT:
        break;
    }
}
