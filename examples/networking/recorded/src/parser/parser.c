// SPDX-License-Identifier: MIT
#include "enl/packet.h"

#include <string.h>

enum { ETH_HLEN_ = 14, IP4_MIN = 20, IP6_HLEN = 40, TCP_MIN = 20, UDP_HLEN = 8, ICMP_HLEN = 8 };
enum { ET_IPV4 = 0x0800, ET_VLAN = 0x8100, ET_IPV6 = 0x86DD };
enum { P_HOPOPT = 0, P_ICMP = 1, P_TCP = 6, P_UDP = 17, P_ROUTING = 43, P_FRAG = 44,
       P_ICMPV6 = 58, P_DSTOPT = 60 };

uint32_t enl_sum(const uint8_t *d, size_t len, uint32_t sum)
{
    while (len > 1) {
        sum += enl_be16(d);
        sum = (sum & 0xFFFF) + (sum >> 16); /* fold early: no overflow on any length */
        d += 2;
        len -= 2;
    }
    if (len)
        sum += (uint32_t)d[0] << 8; /* odd byte is the high half */
    return sum;
}

uint16_t enl_fold(uint32_t sum)
{
    while (sum >> 16)
        sum = (sum & 0xFFFF) + (sum >> 16);
    return (uint16_t)~sum;
}

uint16_t enl_checksum(const uint8_t *d, size_t len) { return enl_fold(enl_sum(d, len, 0)); }

static enum enl_status l4_checksum(const struct enl_packet *p, const uint8_t *l4, size_t len)
{
    uint32_t sum = 0;

    if (p->ip_proto != P_ICMP) { /* everything except ICMPv4 covers a pseudo-header */
        size_t alen = p->ip_version == 4 ? 4 : 16;
        sum = enl_sum(p->src_ip, alen, sum);
        sum = enl_sum(p->dst_ip, alen, sum);
        sum += p->ip_proto;
        sum += (uint32_t)(len >> 16) + (uint32_t)(len & 0xFFFF);
    }
    return enl_fold(enl_sum(l4, len, sum)) == 0 ? ENL_OK : ENL_E_BAD_CHECKSUM;
}

static enum enl_status parse_l4(const uint8_t *l4, size_t len, struct enl_packet *p)
{
    size_t hlen;

    switch (p->ip_proto) {
    case P_TCP:
        if (len < TCP_MIN)
            return ENL_E_TRUNCATED;
        hlen = (size_t)(l4[12] >> 4) * 4;
        if (hlen < TCP_MIN || hlen > len)
            return ENL_E_BAD_LENGTH;
        p->src_port = enl_be16(l4);
        p->dst_port = enl_be16(l4 + 2);
        p->tcp_seq = enl_be32(l4 + 4);
        p->tcp_ack = enl_be32(l4 + 8);
        p->tcp_flags = l4[13];
        break;
    case P_UDP: {
        if (len < UDP_HLEN)
            return ENL_E_TRUNCATED;
        size_t ulen = enl_be16(l4 + 4);
        if (ulen < UDP_HLEN || ulen > len)
            return ENL_E_BAD_LENGTH;
        len = ulen;
        hlen = UDP_HLEN;
        p->src_port = enl_be16(l4);
        p->dst_port = enl_be16(l4 + 2);
        break;
    }
    case P_ICMP:
    case P_ICMPV6:
        if (len < ICMP_HLEN)
            return ENL_E_TRUNCATED;
        hlen = ICMP_HLEN;
        p->icmp_type = l4[0];
        p->icmp_code = l4[1];
        break;
    default:
        return ENL_E_UNSUPPORTED;
    }
    p->payload = l4 + hlen;
    p->payload_len = len - hlen;

    if (p->fragmented)
        return ENL_OK; /* checksum needs the reassembled datagram */
    /* UDP over IPv4 may omit the checksum (stored as 0). Over IPv6 it may not. */
    if (p->ip_proto == P_UDP && p->ip_version == 4 && enl_be16(l4 + 6) == 0)
        return ENL_OK;
    return l4_checksum(p, l4, len);
}

static enum enl_status parse_ipv4(const uint8_t *ip, size_t len, struct enl_packet *p)
{
    if (len < IP4_MIN)
        return ENL_E_TRUNCATED;
    if ((ip[0] >> 4) != 4)
        return ENL_E_BAD_VERSION;
    size_t ihl = (size_t)(ip[0] & 0x0F) * 4;
    size_t total = enl_be16(ip + 2);
    if (ihl < IP4_MIN || total < ihl)
        return ENL_E_BAD_LENGTH;
    if (total > len)
        return ENL_E_TRUNCATED; /* never trust total_length past the buffer */
    if (enl_checksum(ip, ihl) != 0)
        return ENL_E_BAD_CHECKSUM;

    p->ip_version = 4;
    p->ttl = ip[8];
    p->ip_proto = ip[9];
    memcpy(p->src_ip, ip + 12, 4);
    memcpy(p->dst_ip, ip + 16, 4);
    uint16_t frag = enl_be16(ip + 6);
    p->fragmented = (frag & 0x3FFF) != 0; /* MF bit or non-zero offset */
    if (frag & 0x1FFF)
        return ENL_E_FRAGMENT;
    /* total, not len: Ethernet pads short frames to 60 bytes */
    return parse_l4(ip + ihl, total - ihl, p);
}

static enum enl_status parse_ipv6(const uint8_t *ip, size_t len, struct enl_packet *p)
{
    if (len < IP6_HLEN)
        return ENL_E_TRUNCATED;
    if ((ip[0] >> 4) != 6)
        return ENL_E_BAD_VERSION;
    size_t plen = enl_be16(ip + 4);
    if (plen > len - IP6_HLEN)
        return ENL_E_TRUNCATED;

    p->ip_version = 6;
    p->ttl = ip[7];
    memcpy(p->src_ip, ip + 8, 16);
    memcpy(p->dst_ip, ip + 24, 16);

    uint8_t next = ip[6];
    const uint8_t *q = ip + IP6_HLEN;
    size_t left = plen;
    /* each step consumes at least 8 bytes, so the chain always terminates */
    while (next == P_HOPOPT || next == P_ROUTING || next == P_DSTOPT || next == P_FRAG) {
        if (left < 8)
            return ENL_E_TRUNCATED;
        size_t ext = next == P_FRAG ? 8 : (size_t)(q[1] + 1) * 8;
        if (ext > left)
            return ENL_E_BAD_LENGTH;
        if (next == P_FRAG) {
            uint16_t off = enl_be16(q + 2);
            p->fragmented = (off & 0xFFF9) != 0;
            if (off & 0xFFF8) {
                p->ip_proto = q[0];
                return ENL_E_FRAGMENT;
            }
        }
        next = q[0];
        q += ext;
        left -= ext;
    }
    p->ip_proto = next;
    if (next == P_ICMP)
        return ENL_E_UNSUPPORTED; /* ICMPv4 inside IPv6 is not a thing */
    return parse_l4(q, left, p);
}

enum enl_status enl_parse(const uint8_t *buf, size_t len, struct enl_packet *out)
{
    memset(out, 0, sizeof(*out));
    if (!buf || len < ETH_HLEN_)
        return ENL_E_TRUNCATED;
    memcpy(out->dst_mac, buf, 6);
    memcpy(out->src_mac, buf + 6, 6);
    size_t off = ETH_HLEN_;
    out->ethertype = enl_be16(buf + 12);
    if (out->ethertype == ET_VLAN) {
        if (len < off + 4)
            return ENL_E_TRUNCATED;
        out->has_vlan = 1;
        out->vlan_id = enl_be16(buf + 14) & 0x0FFF;
        out->ethertype = enl_be16(buf + 16);
        off += 4;
    }
    if (out->ethertype == ET_IPV4)
        return parse_ipv4(buf + off, len - off, out);
    if (out->ethertype == ET_IPV6)
        return parse_ipv6(buf + off, len - off, out);
    return ENL_E_UNSUPPORTED;
}

const char *enl_status_str(enum enl_status s)
{
    static const char *const names[] = {"ok", "truncated", "bad-length", "bad-version",
                                        "bad-checksum", "unsupported", "fragment"};
    return (unsigned)s < sizeof(names) / sizeof(names[0]) ? names[s] : "unknown";
}
