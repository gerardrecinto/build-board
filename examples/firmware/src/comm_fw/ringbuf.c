// SPDX-License-Identifier: Apache-2.0
#include "accel/ringbuf.h"
#include <string.h>

int rb_init(rb_t *rb, uint8_t *storage, uint32_t size)
{
    if (!rb || !storage || size == 0 || (size & (size - 1)) != 0)
        return -1;
    rb->buf = storage;
    rb->size = size;
    rb->head = 0;
    rb->tail = 0;
    return 0;
}

uint32_t rb_used(const rb_t *rb)
{
    uint32_t head = __atomic_load_n(&rb->head, __ATOMIC_ACQUIRE);
    uint32_t tail = __atomic_load_n(&rb->tail, __ATOMIC_ACQUIRE);
    return head - tail;
}

uint32_t rb_free(const rb_t *rb)
{
    return rb->size - rb_used(rb);
}

int rb_write(rb_t *rb, const void *data, uint32_t len)
{
    if (len > rb_free(rb))
        return 0;
    uint32_t head = rb->head;
    uint32_t idx = head & (rb->size - 1);
    uint32_t first = rb->size - idx;
    if (first > len)
        first = len;
    memcpy(rb->buf + idx, data, first);
    memcpy(rb->buf, (const uint8_t *)data + first, len - first);
    __atomic_store_n(&rb->head, head + len, __ATOMIC_RELEASE);
    return 1;
}

int rb_read(rb_t *rb, void *out, uint32_t len)
{
    if (len > rb_used(rb))
        return 0;
    uint32_t tail = rb->tail;
    uint32_t idx = tail & (rb->size - 1);
    uint32_t first = rb->size - idx;
    if (first > len)
        first = len;
    memcpy(out, rb->buf + idx, first);
    memcpy((uint8_t *)out + first, rb->buf, len - first);
    __atomic_store_n(&rb->tail, tail + len, __ATOMIC_RELEASE);
    return 1;
}
