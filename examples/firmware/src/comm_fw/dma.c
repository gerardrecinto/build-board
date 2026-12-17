// SPDX-License-Identifier: Apache-2.0
#include "accel/dma.h"
#include <string.h>

void dma_init(dma_t *d, uint32_t chunk)
{
    memset(d, 0, sizeof *d);
    d->chunk = chunk ? chunk : 64;
}

static int in_range(uint32_t dev_size, uint32_t off, uint32_t len)
{
    return off <= dev_size && len <= dev_size - off; /* no overflow on off + len */
}

static int start(dma_t *d, uint8_t *dst, const uint8_t *src, uint32_t len)
{
    d->dst = dst;
    d->src = src;
    d->len = len;
    d->moved = 0;
    d->state = len ? DMA_BUSY : DMA_DONE;
    return 0;
}

int dma_to_device(dma_t *d, uint8_t *dev_mem, uint32_t dev_size, uint32_t dev_off,
                  const void *host, uint32_t len)
{
    if (!in_range(dev_size, dev_off, len)) {
        d->state = DMA_ERR_RANGE;
        return -1;
    }
    return start(d, dev_mem + dev_off, host, len);
}

int dma_from_device(dma_t *d, void *host, const uint8_t *dev_mem, uint32_t dev_size,
                    uint32_t dev_off, uint32_t len)
{
    if (!in_range(dev_size, dev_off, len)) {
        d->state = DMA_ERR_RANGE;
        return -1;
    }
    return start(d, host, dev_mem + dev_off, len);
}

void dma_tick(dma_t *d)
{
    if (d->state != DMA_BUSY)
        return;
    if (d->inject_bus_error) {
        d->state = DMA_ERR_BUS;
        d->inject_bus_error = 0;
        return;
    }
    uint32_t n = d->len - d->moved;
    if (n > d->chunk)
        n = d->chunk;
    memcpy(d->dst + d->moved, d->src + d->moved, n);
    d->moved += n;
    if (d->moved == d->len)
        d->state = DMA_DONE;
}

uint32_t dma_run(dma_t *d)
{
    uint32_t ticks = 0;
    while (d->state == DMA_BUSY) {
        dma_tick(d);
        ticks++;
    }
    return ticks;
}
