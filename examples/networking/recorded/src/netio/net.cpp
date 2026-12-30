// SPDX-License-Identifier: MIT
#include "enl/net.hpp"
#include "enl/log.hpp"

#include <algorithm>
#include <map>
#include <netdb.h>
#include <netinet/in.h>
#include <poll.h>
#include <sys/epoll.h>
#include <sys/socket.h>
#include <vector>

namespace enl {
namespace {

UniqueFd bind_any(int type, std::uint16_t port)
{
    UniqueFd fd = check_fd(::socket(AF_INET6, type | SOCK_NONBLOCK | SOCK_CLOEXEC, 0), "socket");
    int off = 0, on = 1;
    ::setsockopt(fd.get(), IPPROTO_IPV6, IPV6_V6ONLY, &off, sizeof(off));
    ::setsockopt(fd.get(), SOL_SOCKET, SO_REUSEADDR, &on, sizeof(on));
    sockaddr_in6 a{};
    a.sin6_family = AF_INET6;
    a.sin6_addr = in6addr_any;
    a.sin6_port = htons(port);
    if (::bind(fd.get(), reinterpret_cast<sockaddr *>(&a), sizeof(a)) < 0)
        throw std::system_error(errno, std::generic_category(), "bind");
    return fd;
}

constexpr std::size_t kMaxPending = std::size_t{256} * 1024; // stop reading a client that will not read

struct Client {
    UniqueFd fd;
    std::vector<char> pending; // echoed bytes the socket has not accepted yet
    bool eof = false;
};

void update_interest(int ep, const Client &c)
{
    epoll_event ev{};
    if (!c.eof && c.pending.size() < kMaxPending)
        ev.events |= EPOLLIN;
    if (!c.pending.empty())
        ev.events |= EPOLLOUT;
    ev.data.fd = c.fd.get();
    ::epoll_ctl(ep, EPOLL_CTL_MOD, c.fd.get(), &ev);
}

// false: drop the client
bool flush(Client &c)
{
    std::size_t done = 0;
    while (done < c.pending.size()) {
        ssize_t n = ::send(c.fd.get(), c.pending.data() + done, c.pending.size() - done, MSG_NOSIGNAL);
        if (n < 0) {
            if (errno == EINTR)
                continue;
            if (errno == EAGAIN)
                break;
            return false;
        }
        done += static_cast<std::size_t>(n);
    }
    c.pending.erase(c.pending.begin(), c.pending.begin() + static_cast<std::ptrdiff_t>(done));
    return !(c.eof && c.pending.empty());
}

} // namespace

UniqueFd listen_tcp(std::uint16_t port)
{
    UniqueFd fd = bind_any(SOCK_STREAM, port);
    if (::listen(fd.get(), SOMAXCONN) < 0)
        throw std::system_error(errno, std::generic_category(), "listen");
    return fd;
}

UniqueFd bind_udp(std::uint16_t port) { return bind_any(SOCK_DGRAM, port); }

std::uint16_t local_port(int fd)
{
    sockaddr_in6 a{};
    socklen_t len = sizeof(a);
    if (::getsockname(fd, reinterpret_cast<sockaddr *>(&a), &len) < 0)
        throw std::system_error(errno, std::generic_category(), "getsockname");
    return ntohs(a.sin6_port);
}

UniqueFd connect_tcp(const std::string &host, std::uint16_t port, std::chrono::milliseconds timeout,
                     int &err)
{
    using clock = std::chrono::steady_clock;
    const auto deadline = clock::now() + timeout;
    addrinfo hints{}, *res = nullptr;
    hints.ai_socktype = SOCK_STREAM;
    if (::getaddrinfo(host.c_str(), std::to_string(port).c_str(), &hints, &res) != 0) {
        err = EHOSTUNREACH; // name did not resolve
        return {};
    }
    err = EHOSTUNREACH;
    UniqueFd out;
    for (addrinfo *ai = res; ai && !out; ai = ai->ai_next) {
        UniqueFd fd(::socket(ai->ai_family, ai->ai_socktype | SOCK_NONBLOCK | SOCK_CLOEXEC, 0));
        if (!fd) {
            err = errno;
            continue;
        }
        if (::connect(fd.get(), ai->ai_addr, ai->ai_addrlen) == 0) {
            out = std::move(fd);
            break;
        }
        if (errno != EINPROGRESS) {
            err = errno;
            continue;
        }
        pollfd p{fd.get(), POLLOUT, 0};
        int rc;
        do {
            auto left = std::chrono::duration_cast<std::chrono::milliseconds>(deadline - clock::now());
            rc = ::poll(&p, 1, static_cast<int>(std::max<long long>(0, left.count())));
        } while (rc < 0 && errno == EINTR);
        if (rc == 0) {
            err = ETIMEDOUT;
            continue;
        }
        // writable does not mean connected: the result is in SO_ERROR
        int soerr = 0;
        socklen_t len = sizeof(soerr);
        ::getsockopt(fd.get(), SOL_SOCKET, SO_ERROR, &soerr, &len);
        if (soerr) {
            err = soerr;
            continue;
        }
        out = std::move(fd);
    }
    ::freeaddrinfo(res);
    if (out)
        err = 0;
    return out;
}

void serve_echo(int tcp_fd, int udp_fd, int stop_fd)
{
    UniqueFd ep = check_fd(::epoll_create1(EPOLL_CLOEXEC), "epoll_create1");
    for (int fd : {tcp_fd, udp_fd, stop_fd}) {
        epoll_event ev{};
        ev.events = EPOLLIN;
        ev.data.fd = fd;
        if (::epoll_ctl(ep.get(), EPOLL_CTL_ADD, fd, &ev) < 0)
            throw std::system_error(errno, std::generic_category(), "epoll_ctl");
    }
    std::map<int, Client> clients;
    char buf[65536];
    epoll_event events[64];
    for (;;) {
        int n = ::epoll_wait(ep.get(), events, 64, -1);
        if (n < 0) {
            if (errno == EINTR)
                continue;
            throw std::system_error(errno, std::generic_category(), "epoll_wait");
        }
        for (int i = 0; i < n; ++i) {
            const int fd = events[i].data.fd;
            if (fd == stop_fd)
                return;
            if (fd == tcp_fd) {
                for (;;) {
                    UniqueFd c(::accept4(tcp_fd, nullptr, nullptr, SOCK_NONBLOCK | SOCK_CLOEXEC));
                    if (!c)
                        break;
                    epoll_event ev{};
                    ev.events = EPOLLIN;
                    ev.data.fd = c.get();
                    if (::epoll_ctl(ep.get(), EPOLL_CTL_ADD, c.get(), &ev) == 0) {
                        const int cfd = c.get();
                        clients[cfd] = Client{std::move(c), {}, false};
                        log("info", "accept", "fd=" + std::to_string(cfd));
                    }
                }
                continue;
            }
            if (fd == udp_fd) {
                for (;;) {
                    sockaddr_storage from{};
                    socklen_t flen = sizeof(from);
                    ssize_t r = ::recvfrom(udp_fd, buf, sizeof(buf), 0,
                                           reinterpret_cast<sockaddr *>(&from), &flen);
                    if (r < 0)
                        break;
                    ::sendto(udp_fd, buf, static_cast<std::size_t>(r), 0,
                             reinterpret_cast<sockaddr *>(&from), flen);
                }
                continue;
            }
            auto it = clients.find(fd);
            if (it == clients.end())
                continue;
            Client &c = it->second;
            bool alive = !(events[i].events & EPOLLERR);
            if (alive && (events[i].events & (EPOLLIN | EPOLLHUP)) && !c.eof) {
                ssize_t r = ::recv(fd, buf, sizeof(buf), 0);
                if (r > 0)
                    c.pending.insert(c.pending.end(), buf, buf + r);
                else if (r == 0)
                    c.eof = true;
                else if (errno != EAGAIN && errno != EINTR)
                    alive = false;
            }
            if (alive)
                alive = flush(c);
            if (alive)
                update_interest(ep.get(), c);
            else
                clients.erase(it); // closing the fd removes it from epoll
        }
    }
}

} // namespace enl
