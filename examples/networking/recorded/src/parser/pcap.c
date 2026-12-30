// SPDX-License-Identifier: MIT
#include "enl/pcap.h"

static uint32_t u32(const struct enl_pcap *p, const uint8_t *b)
{
    uint32_t v = (uint32_t)b[0] | ((uint32_t)b[1] << 8) | ((uint32_t)b[2] << 16) | ((uint32_t)b[3] << 24);
    if (p->swapped)
        v = (v >> 24) | ((v >> 8) & 0xFF00) | ((v << 8) & 0xFF0000) | (v << 24);
    return v;
}

int enl_pcap_open(struct enl_pcap *p, FILE *f)
{
    uint8_t h[24];
    p->f = f;
    p->swapped = 0;
    if (fread(h, 1, sizeof(h), f) != sizeof(h))
        return -1;
    uint32_t magic = u32(p, h);
    if (magic == 0xd4c3b2a1u || magic == 0x4d3cb2a1u)
        p->swapped = 1;
    else if (magic != 0xa1b2c3d4u && magic != 0xa1b23c4du)
        return -1;
    p->linktype = u32(p, h + 20);
    return 0;
}

int enl_pcap_next(struct enl_pcap *p, uint8_t *buf, size_t cap, size_t *len)
{
    uint8_t h[16];
    size_t n = fread(h, 1, sizeof(h), p->f);
    if (n == 0)
        return 0;
    if (n != sizeof(h))
        return -1;
    uint32_t incl = u32(p, h + 8);
    if (incl > cap)
        return -1; /* a hostile length must not overrun the buffer */
    if (fread(buf, 1, incl, p->f) != incl)
        return -1;
    *len = incl;
    return 1;
}
