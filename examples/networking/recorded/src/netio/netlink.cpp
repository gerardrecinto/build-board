// SPDX-License-Identifier: MIT
#include "enl/netlink.hpp"

#include <cstring>
#include <linux/netlink.h>
#include <linux/rtnetlink.h>
#include <net/if.h>
#include <sys/socket.h>

#ifndef IFF_LOWER_UP
#define IFF_LOWER_UP 0x10000
#endif

namespace enl {

std::vector<LinkEvent> parse_link_events(const void *buf, std::size_t len)
{
    std::vector<LinkEvent> out;
    const char *p = static_cast<const char *>(buf);
    // copy headers out with memcpy: the caller's buffer may not be aligned
    while (len >= sizeof(nlmsghdr)) {
        nlmsghdr h;
        std::memcpy(&h, p, sizeof(h));
        if (h.nlmsg_len < sizeof(nlmsghdr) || h.nlmsg_len > len)
            break;
        if ((h.nlmsg_type == RTM_NEWLINK || h.nlmsg_type == RTM_DELLINK) &&
            h.nlmsg_len >= NLMSG_LENGTH(sizeof(ifinfomsg))) {
            ifinfomsg ifi;
            std::memcpy(&ifi, p + NLMSG_HDRLEN, sizeof(ifi));
            LinkEvent ev;
            ev.index = ifi.ifi_index;
            ev.up = ifi.ifi_flags & IFF_UP;
            ev.carrier = ifi.ifi_flags & IFF_LOWER_UP;
            ev.removed = h.nlmsg_type == RTM_DELLINK;
            std::size_t off = NLMSG_SPACE(sizeof(ifinfomsg));
            while (off + sizeof(rtattr) <= h.nlmsg_len) {
                rtattr a;
                std::memcpy(&a, p + off, sizeof(a));
                if (a.rta_len < sizeof(rtattr) || off + a.rta_len > h.nlmsg_len)
                    break;
                if (a.rta_type == IFLA_IFNAME) {
                    const char *s = p + off + RTA_LENGTH(0);
                    ev.name.assign(s, strnlen(s, a.rta_len - RTA_LENGTH(0)));
                }
                off += RTA_ALIGN(a.rta_len);
            }
            out.push_back(std::move(ev));
        }
        const std::size_t step = NLMSG_ALIGN(h.nlmsg_len);
        if (step >= len)
            break;
        p += step;
        len -= step;
    }
    return out;
}

UniqueFd open_link_monitor()
{
    UniqueFd fd = check_fd(::socket(AF_NETLINK, SOCK_RAW | SOCK_CLOEXEC, NETLINK_ROUTE), "netlink");
    sockaddr_nl a{};
    a.nl_family = AF_NETLINK;
    a.nl_groups = RTMGRP_LINK;
    if (::bind(fd.get(), reinterpret_cast<sockaddr *>(&a), sizeof(a)) < 0)
        throw std::system_error(errno, std::generic_category(), "netlink bind");
    return fd;
}

} // namespace enl
