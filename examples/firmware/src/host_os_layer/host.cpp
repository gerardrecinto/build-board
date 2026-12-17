// SPDX-License-Identifier: Apache-2.0
#include "accel/host.hpp"
#include <cstring>

namespace accel_host {

Device Device::open(bool use_irq)
{
    accel_cfg_t cfg{};
    cfg.use_irq = use_irq ? 1 : 0;
    accel_dev_t *d = nullptr;
    accel_status_t s = accel_dev_open(&d, &cfg);
    if (s != ACCEL_OK)
        throw AccelError("open", s);
    return Device(d);
}

std::vector<int8_t> Device::relu(const std::vector<int8_t> &in)
{
    std::vector<int8_t> out(in.size());
    accel_job_t j{};
    j.op = OP_RELU;
    j.in = in.data();
    j.in_len = static_cast<uint32_t>(in.size());
    j.out = out.data();
    j.out_len = static_cast<uint32_t>(out.size());
    accel_status_t s = accel_run(dev_.get(), &j);
    if (s != ACCEL_OK)
        throw AccelError("relu", s);
    out.resize(j.out_len);
    return out;
}

int32_t Device::dot(const std::vector<int8_t> &a, const std::vector<int8_t> &b)
{
    if (a.size() != b.size())
        throw AccelError("dot", ACCEL_E_INVAL);
    std::vector<int8_t> both(a);
    both.insert(both.end(), b.begin(), b.end());
    int32_t v = 0;
    accel_job_t j{};
    j.op = OP_DOT;
    j.in = both.data();
    j.in_len = static_cast<uint32_t>(both.size());
    j.out = &v;
    j.out_len = sizeof v;
    accel_status_t s = accel_run(dev_.get(), &j);
    if (s != ACCEL_OK)
        throw AccelError("dot", s);
    return v;
}

std::vector<int32_t> Device::matvec(const std::vector<int8_t> &w, const std::vector<int8_t> &x,
                                    uint32_t rows)
{
    std::vector<int32_t> out(rows);
    accel_job_t j{};
    j.op = OP_MATVEC;
    j.in = x.data();
    j.in_len = static_cast<uint32_t>(x.size());
    j.weights = w.data();
    j.w_len = static_cast<uint32_t>(w.size());
    j.out = out.data();
    j.out_len = rows * 4;
    accel_status_t s = accel_run(dev_.get(), &j);
    if (s != ACCEL_OK)
        throw AccelError("matvec", s);
    return out;
}

void Device::recover()
{
    accel_status_t s = accel_dev_recover(dev_.get());
    if (s != ACCEL_OK)
        throw AccelError("recover", s);
}

void CompletionBoard::post(Result r)
{
    {
        std::lock_guard<std::mutex> lock(mu_);
        items_.push_back(std::move(r));
    }
    cv_.notify_all();
}

std::vector<Result> CompletionBoard::drain()
{
    std::lock_guard<std::mutex> lock(mu_);
    std::vector<Result> out;
    out.swap(items_);
    return out;
}

size_t CompletionBoard::size() const
{
    std::lock_guard<std::mutex> lock(mu_);
    return items_.size();
}

bool CompletionBoard::wait_for_count(size_t n, std::chrono::milliseconds timeout) const
{
    std::unique_lock<std::mutex> lock(mu_);
    return cv_.wait_for(lock, timeout, [&] { return items_.size() >= n; });
}

DeviceManager::DeviceManager(bool use_irq)
    : board_(std::make_shared<CompletionBoard>()), dev_(Device::open(use_irq))
{
    thread_ = std::thread([this] { worker(); });
}

DeviceManager::~DeviceManager()
{
    {
        std::lock_guard<std::mutex> lock(mu_);
        stop_ = true;
    }
    cv_.notify_all();
    if (thread_.joinable())
        thread_.join();
}

uint64_t DeviceManager::submit(Request r)
{
    std::lock_guard<std::mutex> lock(mu_);
    r.id = next_id_++;
    uint64_t id = r.id;
    queue_.push_back(std::move(r));
    cv_.notify_one();
    return id;
}

bool DeviceManager::wait_for(size_t n, std::chrono::milliseconds timeout) const
{
    return board_->wait_for_count(n, timeout);
}

void DeviceManager::worker()
{
    for (;;) {
        Request req;
        {
            std::unique_lock<std::mutex> lock(mu_);
            cv_.wait(lock, [this] { return stop_ || !queue_.empty(); });
            if (queue_.empty())
                return; // stop requested and nothing left
            req = std::move(queue_.front());
            queue_.pop_front();
        }
        Result res;
        res.id = req.id;
        try {
            if (req.inject)
                dev_.inject_fault(req.inject);
            switch (req.kind) {
            case Request::Kind::Relu:
                for (int8_t v : dev_.relu(req.a))
                    res.values.push_back(v);
                break;
            case Request::Kind::Dot:
                res.values.push_back(dev_.dot(req.a, req.b));
                break;
            case Request::Kind::Matvec:
                res.values = dev_.matvec(req.b, req.a, req.rows);
                break;
            }
        } catch (const AccelError &e) {
            res.status = e.status();
        }
        board_->post(std::move(res));
    }
}

} // namespace accel_host
