// SPDX-License-Identifier: Apache-2.0
#include "accel/frame.h"

uint16_t crc16_ccitt(const uint8_t *data, uint32_t len, uint16_t crc)
{
    for (uint32_t i = 0; i < len; i++) {
        crc ^= (uint16_t)data[i] << 8;
        for (int b = 0; b < 8; b++)
            crc = (crc & 0x8000u) ? (uint16_t)((crc << 1) ^ 0x1021u) : (uint16_t)(crc << 1);
    }
    return crc;
}

uint32_t frame_encode(uint8_t type, const uint8_t *payload, uint8_t len,
                      uint8_t *out, uint32_t out_size)
{
    uint32_t total = (uint32_t)len + FRAME_OVERHEAD;
    if (out_size < total)
        return 0;
    out[0] = FRAME_SOF;
    out[1] = type;
    out[2] = len;
    for (uint32_t i = 0; i < len; i++)
        out[3 + i] = payload[i];
    uint16_t crc = crc16_ccitt(out + 1, 2u + len, 0xFFFFu);
    out[3 + len] = (uint8_t)(crc >> 8);
    out[4 + len] = (uint8_t)crc;
    return total;
}

void frame_dec_init(frame_dec_t *d)
{
    d->state = FD_WAIT_SOF;
    d->len = 0;
    d->pos = 0;
}

frame_result_t frame_dec_feed(frame_dec_t *d, uint8_t byte)
{
    switch (d->state) {
    case FD_WAIT_SOF:
        if (byte == FRAME_SOF)
            d->state = FD_TYPE;
        break;
    case FD_TYPE:
        d->type = byte;
        d->state = FD_LEN;
        break;
    case FD_LEN:
        d->len = byte;
        d->pos = 0;
        d->state = byte ? FD_PAYLOAD : FD_CRC_HI;
        break;
    case FD_PAYLOAD:
        d->payload[d->pos++] = byte;
        if (d->pos == d->len)
            d->state = FD_CRC_HI;
        break;
    case FD_CRC_HI:
        d->crc_rx = (uint16_t)byte << 8;
        d->state = FD_CRC_LO;
        break;
    case FD_CRC_LO: {
        d->crc_rx |= byte;
        uint8_t hdr[2] = { d->type, d->len };
        uint16_t crc = crc16_ccitt(hdr, 2, 0xFFFFu);
        crc = crc16_ccitt(d->payload, d->len, crc);
        d->state = FD_WAIT_SOF;
        return crc == d->crc_rx ? FRAME_OK : FRAME_BAD_CRC;
    }
    }
    return FRAME_NONE;
}
