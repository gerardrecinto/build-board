// SPDX-License-Identifier: Apache-2.0
#include "accel/queues.h"

int accel_cmdq_init(accel_queue_t *q, uint8_t *storage, uint32_t size)
{
    q->dropped = 0;
    return rb_init(&q->rb, storage, size);
}

int accel_cmdq_push(accel_queue_t *q, const accel_cmd_t *c)
{
    if (!rb_write(&q->rb, c, sizeof *c)) {
        q->dropped++;
        return 0;
    }
    return 1;
}

int accel_cmdq_pop(accel_queue_t *q, accel_cmd_t *c)
{
    return rb_read(&q->rb, c, sizeof *c);
}

int accel_cmplq_push(accel_queue_t *q, const accel_cmpl_t *c)
{
    if (!rb_write(&q->rb, c, sizeof *c)) {
        q->dropped++;
        return 0;
    }
    return 1;
}

int accel_cmplq_pop(accel_queue_t *q, accel_cmpl_t *c)
{
    return rb_read(&q->rb, c, sizeof *c);
}
